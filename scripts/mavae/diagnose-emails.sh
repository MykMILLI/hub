#!/usr/bin/env bash
# Read-only: which emails Home Hub has for each person (what it sends to MILLITOP).
#   (Get-Content -Raw scripts\mavae\diagnose-emails.sh) -replace "`r","" | ssh mfin-225 bash -s
docker exec homehub-prod python3 -c "
import sqlite3
c = sqlite3.connect('/app/data/app.db')
for name, email, role, tier in c.execute('select name, email, role, access_tier from family_member order by name'):
    print(f'   {name:<16} {role or \"\":<9} {tier or \"\":<10} {email or \"(no email)\"}')
"
