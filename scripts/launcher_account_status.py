"""The account part of the launcher's status, for the Blood backend (blood/status.blood).

Saved sign-ins, their expiry and the Keychain helper stay in Python: Blood asks for the answer and never reads them."""
import json
import sys

import launcher_accounts as accounts

if __name__ == '__main__':
    print(json.dumps(accounts.status(sys.argv[1])))
