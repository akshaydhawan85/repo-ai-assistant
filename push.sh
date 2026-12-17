#!/bin/sh
# Run from this folder. The GitHub repo (empty, public) already exists.
git remote add origin https://github.com/akshaydhawan85/repo-ai-assistant.git 2>/dev/null || git remote set-url origin https://github.com/akshaydhawan85/repo-ai-assistant.git
git push -u origin main
