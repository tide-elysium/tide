name: update-radar

on:
  schedule:
    - cron: "*/5 * * * *"
  workflow_dispatch:

concurrency:
  group: radar

permissions:
  contents: write

jobs:
  update:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Fetch data
        run: |
          mkdir -p out
          git fetch origin data || true
          git show FETCH_HEAD:history.json > out/history.json 2>/dev/null || rm -f out/history.json
          python3 .github/workflows/update_data.py out
          ls -la out

      - name: Publish
        working-directory: out
        env:
          TOKEN: ${{ github.token }}
        run: |
          git init -q -b data
          git config user.name tide-bot
          git config user.email tideelysium@proton.me
          git add -A
          git commit -qm "update radar"
          git push -f "https://x-access-token:${TOKEN}@github.com/${{ github.repository }}.git" data
