"""Operator-assisted recovery after reviewing a disputed claim or lost mailbox."""

import os
import re
import secrets
from time import monotonic

from dotenv import load_dotenv

from storage.saved_profiles import ProfileStore, username_key


def recover(store, username, replacement):
    name = username_key(username)
    replacement = replacement.strip().lower()
    if len(replacement) > 254 or not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", replacement):
        raise ValueError("Enter one valid replacement email address.")
    with store.connect() as db:
        row = db.execute("SELECT updated_at, owner_email FROM letterboxd_profiles WHERE username = %s",
                         (name,)).fetchone()
    if not row or not row[1] or row[1] == replacement:
        raise ValueError("Recovery requires a linked profile and a different email address.")
    version, owner = row
    bio = "LBA-" + secrets.token_hex(12)
    inbox = "reply-" + secrets.token_hex(12)
    deadline = monotonic() + 1800
    print(f"Send this temporary bio code privately to the claimant for @{name} only — {bio}")
    print(f"Separately email this private reply code to {replacement} only — {inbox}")
    print("Never publish the reply code. Stop if ownership of the saved data is disputed.")
    observed = input(f"Paste the code you saw on https://letterboxd.com/{name}/ — ").strip()
    reply = input("Paste the reply code returned from the replacement inbox — ").strip()
    if observed != bio or reply != inbox or monotonic() >= deadline:
        raise ValueError("Proof missing or expired. No changes made.")
    store.manage(name, version, owner, replacement)


if __name__ == "__main__":
    load_dotenv()
    store = ProfileStore(os.environ["PROFILE_DATABASE_URL"])
    try:
        recover(store, input("Reviewed username — "), input("New email — "))
        print("Email changed. Remembered devices revoked. Remove the temporary bio code.")
    finally:
        store.pool.close()
