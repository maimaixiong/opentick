#!/bin/sh
# Fetch the Linux CTP MdApi SDK into a directory for building the bridge.
#
# The CTP SDK is distributed by brokers and by OpenCTP, not by OpenTick. This script
# downloads it from the ctp2rs mirror for convenience; set CTP_SDK_URL to use your own
# mirror or broker SDK layout, and prefer your broker's SDK when you have one.
#
# Usage: ./fetch_sdk.sh [DESTINATION]
# DESTINATION defaults to .ctp-sdk next to this script and receives:
#   include/ThostFtdcMdApi.h
#   include/ThostFtdcUserApiStruct.h
#   include/ThostFtdcUserApiDataType.h
#   lib/thostmduserapi_se.so

set -eu

if ! command -v curl >/dev/null 2>&1; then
    echo "fetch_sdk.sh needs curl to download the CTP SDK" >&2
    exit 1
fi

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
destination=${1:-"$here/.ctp-sdk"}
base=${CTP_SDK_URL:-"https://raw.githubusercontent.com/pseudocodes/ctp2rs/master/ctp-dyn/api/ctp/v6.7.2/v6.7.2_20230913_api_traderapi_se_linux64"}
base=${base%/}

mkdir -p "$destination/include" "$destination/lib"

fetch() {
    url=$1
    output=$2
    if [ -s "$output" ]; then
        return
    fi
    echo "fetching $url"
    # Abort a stalled transfer instead of waiting forever, then retry it.
    if ! curl -fsSL --connect-timeout 15 --speed-time 30 --speed-limit 1024 \
        --retry 3 --retry-delay 2 "$url" -o "$output.tmp"; then
        rm -f "$output.tmp"
        return 1
    fi
    mv "$output.tmp" "$output"
}

fetch "$base/ThostFtdcMdApi.h" "$destination/include/ThostFtdcMdApi.h"
fetch "$base/ThostFtdcUserApiStruct.h" "$destination/include/ThostFtdcUserApiStruct.h"
fetch "$base/ThostFtdcUserApiDataType.h" "$destination/include/ThostFtdcUserApiDataType.h"
fetch "$base/thostmduserapi_se.so" "$destination/lib/thostmduserapi_se.so"
chmod 755 "$destination/lib/thostmduserapi_se.so"

echo "CTP SDK ready at $destination"
