# Build the CTP market-data bridge. Point CTP_HOME at the CTP SDK directory:
#
#   CTP_HOME/include/ThostFtdcMdApi.h
#   CTP_HOME/include/ThostFtdcUserApiStruct.h
#   CTP_HOME/include/ThostFtdcUserApiDataType.h
#   CTP_HOME/lib/thostmduserapi_se.so
#
#   make CTP_HOME=/opt/ctp
#
# The SDK .so is not redistributed here; get it from your broker or OpenCTP.
# Set CTP_MD_LIB if your SDK stores the library under a different name/path.

CXX ?= g++
CTP_HOME ?= /opt/ctp
CTP_MD_LIB ?= $(CTP_HOME)/lib/thostmduserapi_se.so
CXXFLAGS ?= -O2 -std=c++17 -Wall -Wextra -Wno-unused-parameter
CPPFLAGS += -I$(CTP_HOME)/include
LDFLAGS += -Wl,-rpath,$(dir $(CTP_MD_LIB))

all: ctp-bridge

ctp-bridge: ctp_md_bridge.cpp
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -o $@ $< $(LDFLAGS) $(CTP_MD_LIB) -lpthread

clean:
	rm -f ctp-bridge

.PHONY: all clean
