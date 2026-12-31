#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later

usage='Usage: mg SHORTCUT [OPTIONS] [URL ...]'
case ${1-} in
    -h|--help) printf '%s\n' "$usage" 'Open an Orbit profile, for example: mg work'; exit 0 ;;
    ''|-*) printf '%s\n' "$usage" >&2; exit 2 ;;
esac

# Follow the installation link, not a second browser on PATH. Restarts and
# profile switches must still see the canonical Malgarin launcher.
script=$(readlink -f -- "$0") || exit 1
exec "${script%/*}/malgarin" --profile "$@"
