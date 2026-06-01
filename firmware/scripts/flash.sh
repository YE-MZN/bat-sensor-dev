#!/bin/bash

set -u # forbid undefined variables
set -e # forbid command failure

devid="$1"

export PATH="/opt/nordic/ncs/toolchains/ef4fc6722e/bin:$PATH"
cd /opt/nordic/ncs/v3.0.2 &&
  west flash -d /Volumes/repo/github/premo-inc/mzn-maq-nrf52-firmware/build --dev-id "$devid" --erase
