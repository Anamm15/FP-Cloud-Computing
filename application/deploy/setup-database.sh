#!/usr/bin/env bash
# Provision the tenant-internal database through the PaaS CLI.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
paas_login
paas storage create "$PAAS_STORAGE"
