import os
import requests

token = os.environ.get("GITHUB_TOKEN")
print("Token read:", "Yes" if token else "No")
if token:
    print("Token prefix:", token[:7] + "...")
    r = requests.get("https://api.github.com/user", headers={"Authorization": f"Bearer {token}"})
    print("Status code:", r.status_code)
    if r.status_code == 200:
        print("Valid Token, user:", r.json().get("login"))