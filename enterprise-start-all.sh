#!/usr/bin/env bash

echo "Warning: enterprise-start-all.sh is deprecated and will be removed in a future release, use start-all.sh instead." >&2
exec ./start-all.sh "$@"
