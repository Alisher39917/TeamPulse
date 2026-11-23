import os
import json
import requests

# Read token from environment
token = os.environ.get("GITHUB_TOKEN")
if not token:
    print("ERROR: GITHUB_TOKEN environment variable is not set.")
    exit(1)

username = "Alisher39917"  # Your GitHub username

headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github+json"
}

print("Fetching your repositories from GitHub...")
repos = []
page = 1

while True:
    url = f"https://api.github.com/user/repos?per_page=100&page={page}"
    response = requests.get(url, headers=headers)
    if response.status_code != 200:
        print(f"Error fetching repos: {response.status_code} - {response.text}")
        exit(1)

    data = response.json()
    if not data:
        break

    for repo in data:
        # Only add repos you own (not forks)
        if repo["owner"]["login"].lower() == username.lower() and not repo["fork"]:
            repos.append(repo["full_name"])

    if len(data) < 100:
        break
    page += 1

print(f"Found {len(repos)} repositories.")

# Build the new config
config = {
    "start_date": "2024-01-01",  # Track from the beginning of this year
    "end_date": "2026-12-31",
    "users": [username],
    "project_to_repo_dict": {}
}

# Add each repo as its own project in the config
for repo in repos:
    project_name = repo.split("/")[-1]  # Use the repo name as the project name
    config["project_to_repo_dict"][project_name] = [repo]

# Save it to input/github.json
os.makedirs("input", exist_ok=True)
with open("input/github.json", "w") as f:
    json.dump(config, f, indent=4)

print("Successfully updated input/github.json with all your repositories!")
print("You can now run: python generate_report.py")