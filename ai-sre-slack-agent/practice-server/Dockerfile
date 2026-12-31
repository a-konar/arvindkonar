# A pretend Linux server for trying the agent on your own computer.
FROM docker/compose-bin:v2.27.0 AS compose

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      openssh-server sudo git docker.io procps nano ca-certificates \
 && rm -rf /var/lib/apt/lists/* && mkdir -p /run/sshd
COPY --from=compose /docker-compose /usr/lib/docker/cli-plugins/docker-compose

# The shop's files, as the first version in Git
COPY . /srv/shop
WORKDIR /srv/shop
RUN git config --system user.name "Shop Owner" && git config --system user.email "owner@example.com" \
 && git init -q -b main && git add . && git commit -qm "First version" \
 && touch /var/log/shop-deploys.log

# The agent's login: it can only run sre-look
RUN useradd --create-home --shell /bin/bash sre-agent \
 && install -m 755 sre-look /usr/local/bin/sre-look \
 && visudo -cf sudoers-sre-agent && install -m 440 sudoers-sre-agent /etc/sudoers.d/sre-agent \
 && install -d -m 700 -o sre-agent -g sre-agent /home/sre-agent/.ssh \
 && printf 'PasswordAuthentication no\nPermitRootLogin no\nAllowUsers sre-agent\n' > /etc/ssh/sshd_config.d/look-only.conf

# Start with a clean history, so only your own changes show up as recent
RUN : > /var/log/dpkg.log && find /etc -xdev -type f ! -name hosts ! -name hostname ! -name resolv.conf -exec touch -d '30 days ago' {} +

CMD ["sh", "-c", "printf 'restrict,command=\"/usr/local/bin/sre-look\" %s\\n' \"$(cat /run/agent.pub)\" > /home/sre-agent/.ssh/authorized_keys && exec /usr/sbin/sshd -D -e"]
