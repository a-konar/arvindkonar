# AI on-call helper: Grafana to Slack to a read-only SSH look

A demo for a spare Ubuntu server on your home network. Don't put it on the open internet.

![The toy shop sends numbers and logs to Grafana. Grafana alerts Slack. The AI agent looks at Grafana and at what changed on the server, then replies in Slack.](architecture.gif)

Prefer a still picture? See [architecture.svg](architecture.svg).

## 1. Server: the shop and its numbers

```
shop -> OpenTelemetry Collector -> Prometheus (numbers) -> Grafana
                                -> Loki (logs)          ->
```

Everything runs in Docker, six containers in all. To try it on your own computer, run `docker compose up -d` in `server/`, then open the shop at `http://localhost:8080` and the dashboard at `http://localhost:3000/d/toy-shop`. The rest of this guide is for the server.

Install Docker Engine (with the Compose plugin) and Git. Put the contents of `server/` in `/srv/shop`, owned by you, with your user able to run Docker.

```bash
cd /srv/shop
echo "LISTEN=0.0.0.0" > .env     # let your home network open the shop and Grafana
git init && git add . && git commit -m "First version"
sudo touch /var/log/shop-deploys.log && sudo chown $USER /var/log/shop-deploys.log
docker compose up -d
./deploy.sh
```

The shop is at `http://SERVER:8080`. Fake customers start paying straight away, two a second.

**Change how fast they pay** (up to 50 a second, or a rate like `90/min`):

```bash
PAY_RATE=10 docker compose up -d payments
docker logs -f payments
```

**Stop them:** `docker compose stop payments`. With no payments at all, the alert has nothing to measure.

**Try it without Docker**, in two terminals, from `server/`:

```bash
python3 shop.py
python3 payments.py --rate 5 --for 60
```

## 2. Grafana to Slack
1. Slack: create an app called **Grafana Alerts**, turn on Incoming Webhooks, and add one to your public `#alerts` channel.
2. Grafana (`http://SERVER:3000`): change the first login (admin / admin). The data source and the **Omocha toy shop** dashboard are already there.
3. Paste the webhook address into `.env`, next to `docker-compose.yml`:

```
SLACK_WEBHOOK_URL=
```

4. Restart Grafana so it reads the address:

```bash
docker compose up -d grafana
```

The alert is already set up, in `grafana/provisioning/alerting/checkout.yml`. **Checkout is failing** fires when more than 5% of checkouts fail for a minute. It's checked every 30 seconds. Grafana also posts if the shop's numbers disappear completely. Because it lives in a file, you change it there, not in Grafana's pages.

## 3. A login that can only look
On the computer that runs the agent:

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/sre_agent
```

On the server, with your own public key in the `echo` line:

```bash
cd /srv/shop
sudo useradd --create-home --shell /bin/bash sre-agent
sudo install -m 755 sre-look /usr/local/bin/sre-look
sudo visudo -cf sudoers-sre-agent && sudo install -m 440 sudoers-sre-agent /etc/sudoers.d/sre-agent
sudo install -d -m 700 -o sre-agent -g sre-agent /home/sre-agent/.ssh
echo 'restrict,command="/usr/local/bin/sre-look" ssh-ed25519 AAAA...' | sudo tee /home/sre-agent/.ssh/authorized_keys
```

Back on the agent's computer. The first line should work, and the second should be refused:

```bash
ssh -i ~/.ssh/sre_agent sre-agent@SERVER deploys
ssh -i ~/.ssh/sre_agent sre-agent@SERVER "rm -rf /tmp/test"
```

**No spare server? Use the practice one.** It's a small Linux box in Docker on your own computer, with its own copy of the shop's files. Make the key above first, start the shop in `server/`, then:

```bash
cd practice-server
docker compose up -d --build
docker exec practice-server ./deploy.sh
ssh -i ~/.ssh/sre_agent ssh://sre-agent@localhost:2222 deploys
```

In the agent's `.env`, use `SERVER=ssh://sre-agent@localhost:2222`. Only your own computer can log in. For part 5, get onto the server first with `docker exec -it practice-server bash`. To start over with a clean history, run `docker compose down`, then the commands above again.

The practice server can control Docker on your computer, so it can deploy the shop. The agent's login can't: it only gets `sre-look`.

## 4. The agent
Create a **second** Slack app, called SRE Helper. If one app does both jobs, the agent ignores the alerts, because Slack's library skips an app's own messages.

- Socket Mode: on, with an app-level token that has `connections:write`
- Bot scopes: `app_mentions:read`, `channels:history`, `chat:write`, `reactions:write`
- Bot events: `message.channels`, `app_mention`
- Install it, then invite it to `#alerts`

```bash
cd agent
cp env.example .env        # fill it in
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
source .env && python agent.py
```

**What it does in Slack:** it puts 👀 on a new alert and answers in its thread. When Grafana says the alert is resolved, it posts "Fixed!" in the same thread, with how long the alert was open and the last deploy before it cleared, and swaps 👀 for ✅. It only sees messages while it's running.

**It writes a wrap-up and remembers:** when an alert clears, the agent posts a short summary in the thread. It only names a fix it can point to: a deploy that went out during the incident, or something a person said in the thread. Otherwise it asks, and saves your reply word for word. Just answer in the thread, no tag needed.

Each incident is a small text file in `agent/memory/`. Next time the same cause turns up, the card gets a "Seen before" line with the old fix and a link to that Slack thread. You can add a line such as `- note: Never go below 500 ms` to a file, and it shows up too. To share the memory with other AIs, sync that folder to a private S3 bucket or Git repo. Keep it private, because it describes how your systems break. Git skips the folder by default.

**Let it read Grafana:** the agent gets the shop's logs and numbers from Grafana, not from the server. In Grafana, go to **Administration**, then **Service accounts**. Add one with the **Viewer** role, create a token for it, and put that in `.env` as `GRAFANA_TOKEN`. Set `GRAFANA_URL` to where Grafana is.

**The AI, free and local (the default):** install [Ollama](https://ollama.com), then run `ollama pull inkling-2-mini:26b-a5b` (19 GB). Logs, code changes and questions stay on your computer until the answer goes to Slack. It needs about 22 GB of memory while it runs. Any other Ollama model that can use tools also works: change `LOCAL_MODEL` in `.env`.

**Or use Claude (paid):** delete the `LOCAL_MODEL` line, then sign in:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

You need API credit, which a Claude Pro plan doesn't include. Logs, commit diffs and Slack messages in the thread go to Anthropic. Claude Opus 5.6 needs 30-day data retention, so check your company's rules before using this at work.

## 5. Break it
**Bad deploy:** change `payment_timeout_ms` from 2000 to 50 in `config.json`, then:

```bash
git commit -am "Speed up checkout" && ./deploy.sh
```

**Undo it:**

```bash
git revert --no-edit HEAD && ./deploy.sh
```

**Not a deploy:** make the pretend payment company slow, then normal again.

```bash
docker exec shop touch /tmp/payments-slow
docker exec shop rm /tmp/payments-slow
```
