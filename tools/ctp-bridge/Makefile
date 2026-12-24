# Build the CTP market-data bridge.
#
# Point CTP_HOME at a CTP SDK directory:
#
#   CTP_HOME/include/ThostFtdcMdApi.h
#   CTP_HOME/include/ThostFtdcUserApiStruct.h
#   CTP_HOME/include/ThostFtdcUserApiDataType.h
#   CTP_HOME/lib/thostmduserapi_se.so
#
#   make CTP_HOME=/opt/ctp
#
# If that directory has no SDK (for example on a machine where /opt is root-owned),
# the build fetches a project-local copy into .ctp-sdk with fetch_sdk.sh. The SDK .so
# is not redistributed here; get it from your broker or OpenCTP, or set CTP_MD_LIB to
# a library under a different name/path.

CXX ?= g++
CTP_HOME ?= /opt/ctp
# Use CTP_HOME when it holds the headers; otherwise use the local fetched copy.
CTP_SDK ?= $(if $(wildcard $(CTP_HOME)/include/ThostFtdcMdApi.h),$(CTP_HOME),$(CURDIR)/.ctp-sdk)
CTP_MD_LIB ?= $(CTP_SDK)/lib/thostmduserapi_se.so
CXXFLAGS ?= -O2 -std=c++17 -Wall -Wextra -Wno-unused-parameter
CPPFLAGS += -I$(CTP_SDK)/include
LDFLAGS += -Wl,-rpath,$(dir $(CTP_MD_LIB))

all: ctp-bridge

ensure-sdk:
	@if [ ! -f "$(CTP_SDK)/include/ThostFtdcMdApi.h" ] || [ ! -f "$(CTP_SDK)/lib/thostmduserapi_se.so" ]; then \
		echo "CTP SDK not found at $(CTP_HOME); fetching a project-local copy"; \
		./fetch_sdk.sh "$(CTP_SDK)"; \
	fi
	@if [ ! -f "$(CTP_MD_LIB)" ]; then \
		echo "CTP library not found: $(CTP_MD_LIB)"; \
		exit 1; \
	fi

ctp-bridge: ctp_md_bridge.cpp ensure-sdk
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -o $@ $< $(LDFLAGS) $(CTP_MD_LIB) -lpthread

clean:
	rm -f ctp-bridge

.PHONY: all clean ensure-sdk
