#!/usr/bin/env bash
gh pr create \
  --title t \
  --body b
if true; then make; fi
