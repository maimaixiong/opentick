// CTP market-data bridge for OpenTick.
//
// The CTP MdApi is a C++ SDK. This process owns that session and relays live snapshots
// to OpenTick over a line-oriented TCP socket. Keeping CTP out of the OpenTick binary
// means the default build has no CTP dependency; CTP users run this bridge next to it.
//
// Protocol (one event per line, UTF-8/ASCII):
//   tick,<symbol>,<epoch_ms>,<last>,<bid>,<ask>,<volume>,<open_interest>,<trading_day>
//   heartbeat,<epoch_ms>
// The OpenTick adapter may send `subscribe,<symbol>,...`; the bridge ignores it and
// subscribes to the `--symbols` list given at startup. Keep both lists the same.

#include "ThostFtdcMdApi.h"
#include "ThostFtdcUserApiStruct.h"

#include <arpa/inet.h>
#include <cerrno>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <map>
#include <mutex>
#include <netinet/in.h>
#include <string>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <thread>
#include <unistd.h>
#include <utility>
#include <vector>

namespace {

const char* kDefaultListen = "127.0.0.1:7700";
const char* kDefaultFlow = "./ctp_flow/";

struct Snapshot {
    double last = 0.0;
    double bid = 0.0;
    double ask = 0.0;
    double volume = 0.0;
    double open_interest = 0.0;
    unsigned long long epoch_ms = 0;
    unsigned long long seq = 0;
    std::string trading_day;
};

struct Options {
    std::vector<std::string> fronts;
    std::string broker;
    std::string user;
    std::string password;
    std::string flow = kDefaultFlow;
    std::string symbols;
    std::string listen = kDefaultListen;
};

std::mutex g_mu;
std::map<std::string, Snapshot> g_latest;
std::vector<int> g_clients;
unsigned long long g_seq = 0;

void log_line(const std::string& message) {
    fprintf(stderr, "[ctp-bridge] %s\n", message.c_str());
    fflush(stderr);
}

unsigned long long now_ms() {
    struct timeval tv;
    gettimeofday(&tv, nullptr);
    return (unsigned long long)tv.tv_sec * 1000ULL + (unsigned long long)(tv.tv_usec / 1000);
}

bool is_price(double value) {
    // CTP uses DBL_MAX (about 1.8e308) for a field the exchange did not send.
    return value > 0.0 && value < 1e100;
}

std::vector<std::string> split(const std::string& text, char sep) {
    std::vector<std::string> out;
    std::string part;
    for (char c : text) {
        if (c == sep) {
            if (!part.empty()) {
                out.push_back(part);
            }
            part.clear();
        } else {
            part.push_back(c);
        }
    }
    if (!part.empty()) {
        out.push_back(part);
    }
    return out;
}

std::string trim(const std::string& text) {
    size_t first = text.find_first_not_of(" \t\r\n");
    if (first == std::string::npos) {
        return std::string();
    }
    size_t last = text.find_last_not_of(" \t\r\n");
    return text.substr(first, last - first + 1);
}

void usage(const char* program) {
    fprintf(stderr,
            "usage: %s --front tcp://HOST:PORT --broker ID --user USER --password PASS --symbols rb2601,au2602 [options]\n"
            "  --flow DIR        CTP flow directory (default %s)\n"
            "  --listen HOST:PORT  local bridge listen address (default %s; keep it loopback)\n",
            program, kDefaultFlow, kDefaultListen);
}

bool parse_args(int argc, char** argv, Options& options) {
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--help" || arg == "-h") {
            usage(argv[0]);
            return false;
        }
        if (i + 1 >= argc) {
            log_line("missing value for " + arg);
            return false;
        }
        std::string value = argv[++i];
        if (arg == "--front") {
            for (const std::string& front : split(value, ',')) {
                options.fronts.push_back(trim(front));
            }
        } else if (arg == "--broker") {
            options.broker = trim(value);
        } else if (arg == "--user") {
            options.user = trim(value);
        } else if (arg == "--password") {
            options.password = value;
        } else if (arg == "--flow") {
            options.flow = trim(value);
        } else if (arg == "--symbols") {
            options.symbols = trim(value);
        } else if (arg == "--listen") {
            options.listen = trim(value);
        } else {
            log_line("unknown option: " + arg);
            return false;
        }
    }
    return true;
}

bool send_bytes(int fd, const std::string& line) {
    size_t sent = 0;
    while (sent < line.size()) {
        ssize_t n = send(fd, line.data() + sent, line.size() - sent, MSG_NOSIGNAL);
        if (n <= 0) {
            return false;
        }
        sent += (size_t)n;
    }
    return true;
}

void remove_client(int fd) {
    std::lock_guard<std::mutex> lock(g_mu);
    for (size_t i = 0; i < g_clients.size(); ++i) {
        if (g_clients[i] == fd) {
            g_clients.erase(g_clients.begin() + (long)i);
            break;
        }
    }
    close(fd);
}

std::string format_tick(const std::string& symbol, const Snapshot& tick) {
    char line[512];
    snprintf(line, sizeof(line), "tick,%s,%llu,%.6f,%.6f,%.6f,%.0f,%.0f,%s\n",
             symbol.c_str(), tick.epoch_ms, tick.last, tick.bid, tick.ask, tick.volume,
             tick.open_interest, tick.trading_day.empty() ? "-" : tick.trading_day.c_str());
    return std::string(line);
}

void broadcast_line(const std::string& line) {
    std::vector<int> clients;
    {
        std::lock_guard<std::mutex> lock(g_mu);
        clients = g_clients;
    }
    for (int fd : clients) {
        if (!send_bytes(fd, line)) {
            remove_client(fd);
        }
    }
}

void broadcast_loop() {
    std::map<std::string, unsigned long long> sent;
    unsigned long long next_heartbeat = now_ms() + 1000ULL;
    while (true) {
        std::vector<std::pair<std::string, Snapshot>> changed;
        {
            std::lock_guard<std::mutex> lock(g_mu);
            for (const auto& entry : g_latest) {
                auto it = sent.find(entry.first);
                if (it == sent.end() || it->second != entry.second.seq) {
                    changed.push_back(entry);
                    sent[entry.first] = entry.second.seq;
                }
            }
        }
        for (const auto& item : changed) {
            broadcast_line(format_tick(item.first, item.second));
        }
        unsigned long long now = now_ms();
        if (now >= next_heartbeat) {
            broadcast_line("heartbeat," + std::to_string(now) + "\n");
            next_heartbeat = now + 1000ULL;
        }
        usleep(50000);
    }
}

int listen_on(const std::string& address) {
    size_t colon = address.rfind(':');
    if (colon == std::string::npos) {
        log_line("invalid --listen address: " + address);
        return -1;
    }
    std::string host = address.substr(0, colon);
    std::string port_text = address.substr(colon + 1);
    int port = atoi(port_text.c_str());
    if (port <= 0 || port > 65535) {
        log_line("invalid --listen port: " + port_text);
        return -1;
    }
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        log_line("socket failed");
        return -1;
    }
    int one = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((unsigned short)port);
    if (inet_pton(AF_INET, host.c_str(), &addr.sin_addr) != 1) {
        log_line("invalid --listen host (IPv4 expected): " + host);
        close(fd);
        return -1;
    }
    if (bind(fd, (struct sockaddr*)&addr, sizeof(addr)) != 0) {
        log_line("bind failed: " + std::string(strerror(errno)));
        close(fd);
        return -1;
    }
    if (listen(fd, 8) != 0) {
        log_line("listen failed: " + std::string(strerror(errno)));
        close(fd);
        return -1;
    }
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags >= 0) {
        fcntl(fd, F_SETFL, flags | O_NONBLOCK);
    }
    return fd;
}

void accept_loop(int listen_fd) {
    while (true) {
        struct sockaddr_in client_addr;
        socklen_t len = sizeof(client_addr);
        int fd = accept(listen_fd, (struct sockaddr*)&client_addr, &len);
        if (fd < 0) {
            if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
                log_line("accept failed: " + std::string(strerror(errno)));
            }
            usleep(20000);
            continue;
        }
        struct timeval timeout;
        timeout.tv_sec = 1;
        timeout.tv_usec = 0;
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
        std::vector<std::pair<std::string, Snapshot>> current;
        {
            std::lock_guard<std::mutex> lock(g_mu);
            g_clients.push_back(fd);
            for (const auto& entry : g_latest) {
                current.push_back(entry);
            }
        }
        send_bytes(fd, "status,connected\n");
        for (const auto& entry : current) {
            send_bytes(fd, format_tick(entry.first, entry.second));
        }
        log_line("client connected");
    }
}

void copy_field(char* dst, size_t size, const std::string& src) {
    if (size == 0) {
        return;
    }
    size_t n = src.size();
    if (n >= size) {
        n = size - 1;
    }
    memcpy(dst, src.data(), n);
    dst[n] = '\0';
}

class MdSpi final : public CThostFtdcMdSpi {
public:
    MdSpi(CThostFtdcMdApi* api, std::string broker, std::string user,
          std::string password, std::vector<std::string> symbols)
        : api_(api), broker_(std::move(broker)), user_(std::move(user)),
          password_(std::move(password)), symbols_(std::move(symbols)) {}

    void OnFrontConnected() override {
        log_line("front connected; logging in as " + user_ + "@" + broker_);
        CThostFtdcReqUserLoginField request;
        memset(&request, 0, sizeof(request));
        copy_field(request.BrokerID, sizeof(request.BrokerID), broker_);
        copy_field(request.UserID, sizeof(request.UserID), user_);
        copy_field(request.Password, sizeof(request.Password), password_);
        int result = api_->ReqUserLogin(&request, ++request_id_);
        if (result != 0) {
            log_line("ReqUserLogin failed: " + std::to_string(result));
        }
    }

    void OnFrontDisconnected(int reason) override {
        log_line("front disconnected (" + std::to_string(reason) + "); CTP will reconnect");
    }

    void OnRspUserLogin(CThostFtdcRspUserLoginField* response,
                        CThostFtdcRspInfoField* info, int, bool) override {
        if (info != nullptr && info->ErrorID != 0) {
            log_line("login failed: " + std::to_string(info->ErrorID) + " " + info->ErrorMsg);
            return;
        }
        if (response != nullptr) {
            log_line(std::string("login ok, trading day ") + response->TradingDay);
        }
        subscribe_all();
    }

    void OnRspSubMarketData(CThostFtdcSpecificInstrumentField* instrument,
                            CThostFtdcRspInfoField* info, int, bool) override {
        if (info != nullptr && info->ErrorID != 0) {
            std::string name = instrument != nullptr ? instrument->InstrumentID : "";
            log_line("subscribe failed for " + name + ": " + std::to_string(info->ErrorID) + " " + info->ErrorMsg);
        }
    }

    void OnRspError(CThostFtdcRspInfoField* info, int, bool) override {
        if (info != nullptr) {
            log_line("CTP error: " + std::to_string(info->ErrorID) + " " + info->ErrorMsg);
        }
    }

    void OnRtnDepthMarketData(CThostFtdcDepthMarketDataField* data) override {
        if (data == nullptr) {
            return;
        }
        std::string symbol = data->InstrumentID;
        if (symbol.empty()) {
            return;
        }
        double last = data->LastPrice;
        if (!is_price(last)) {
            return;
        }
        Snapshot snapshot;
        snapshot.last = last;
        snapshot.bid = is_price(data->BidPrice1) ? data->BidPrice1 : 0.0;
        snapshot.ask = is_price(data->AskPrice1) ? data->AskPrice1 : 0.0;
        snapshot.volume = data->Volume > 0 ? (double)data->Volume : 0.0;
        snapshot.open_interest = is_price(data->OpenInterest) ? data->OpenInterest : 0.0;
        snapshot.epoch_ms = now_ms();
        snapshot.trading_day = data->TradingDay;
        {
            std::lock_guard<std::mutex> lock(g_mu);
            snapshot.seq = ++g_seq;
            g_latest[symbol] = snapshot;
        }
    }

private:
    void subscribe_all() {
        std::vector<char*> ids;
        ids.reserve(symbols_.size());
        for (std::string& symbol : symbols_) {
            ids.push_back(const_cast<char*>(symbol.c_str()));
        }
        if (ids.empty()) {
            log_line("no symbols configured; nothing to subscribe");
            return;
        }
        int result = api_->SubscribeMarketData(ids.data(), (int)ids.size());
        if (result != 0) {
            log_line("SubscribeMarketData failed: " + std::to_string(result));
        } else {
            log_line("subscribed to " + std::to_string(ids.size()) + " instrument(s)");
        }
    }

    CThostFtdcMdApi* api_;
    std::string broker_;
    std::string user_;
    std::string password_;
    std::vector<std::string> symbols_;
    int request_id_ = 0;
};

}  // namespace

int main(int argc, char** argv) {
    Options options;
    if (!parse_args(argc, argv, options)) {
        return 1;
    }
    if (options.fronts.empty() || options.broker.empty() || options.user.empty() || options.password.empty()) {
        usage(argv[0]);
        return 1;
    }
    std::vector<std::string> symbols;
    for (const std::string& symbol : split(options.symbols, ',')) {
        std::string s = trim(symbol);
        if (!s.empty()) {
            symbols.push_back(s);
        }
    }
    if (symbols.empty()) {
        log_line("--symbols is required, for example --symbols rb2601,au2602");
        return 1;
    }
    if (options.flow.empty() || options.flow.back() != '/') {
        options.flow.push_back('/');
    }
    mkdir(options.flow.c_str(), 0755);

    signal(SIGPIPE, SIG_IGN);

    int listen_fd = listen_on(options.listen);
    if (listen_fd < 0) {
        return 1;
    }
    std::thread accept_thread(accept_loop, listen_fd);
    std::thread broadcast_thread(broadcast_loop);
    accept_thread.detach();
    broadcast_thread.detach();

    CThostFtdcMdApi* api = CThostFtdcMdApi::CreateFtdcMdApi(options.flow.c_str());
    if (api == nullptr) {
        log_line("CreateFtdcMdApi failed");
        return 1;
    }
    MdSpi spi(api, options.broker, options.user, options.password, symbols);
    api->RegisterSpi(&spi);
    for (std::string& front : options.fronts) {
        api->RegisterFront(const_cast<char*>(front.c_str()));
    }
    api->Init();
    log_line("waiting for CTP on " + std::to_string(options.fronts.size()) + " front(s)");
    api->Join();
    api->Release();
    return 0;
}
