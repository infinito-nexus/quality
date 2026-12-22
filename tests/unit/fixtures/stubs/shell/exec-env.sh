#!/bin/sh
data="$0.stub"
while IFS= read -r assignment || [ -n "$assignment" ]; do
  export "${assignment?}"
done < "$data/env"
IFS= read -r real < "$data/real" || [ -n "$real" ]
exec "$real" "$@"
