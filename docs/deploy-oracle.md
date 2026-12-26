# Deploy on Oracle Cloud

This puts the whole app on one Always Free server: the website, the API, PostgreSQL and a proxy that gets an HTTPS certificate by itself. The same script works on any Ubuntu 24.04 server.

## 1. Create an account

Sign up at [oracle.com/cloud/free](https://www.oracle.com/cloud/free/). Oracle asks for a card to check who you are. Choose the home region near your users, because Always Free servers can only be created there and it cannot be changed. The free limits do change, so check [Oracle's page](https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm).

## 2. Create the network

In the console, open **Networking > Virtual cloud networks > Start VCN Wizard** and choose **Create VCN with Internet Connectivity**. Keep the suggested values.

Open the new network, then its **Default Security List**, and add three ingress rules with source `0.0.0.0/0`:

| Protocol | Destination port | For |
|---|---|---|
| TCP | 80 | Getting the certificate, and sending visitors to HTTPS |
| TCP | 443 | The app |
| UDP | 443 | Faster connections (optional) |

## 3. Create the server

Open **Compute > Instances > Create instance**:

1. **Image:** Canonical Ubuntu 24.04.
2. **Shape:** Ampere, `VM.Standard.A1.Flex`, with 2 OCPUs and 12 GB of memory, or whatever your free limit is. Check that it says "Always Free-eligible".
3. **Networking:** the network from step 2, its **public** subnet, and a public IPv4 address.
4. **SSH keys:** download the private key. It is the only way into the server.
5. **Advanced options > Management > Cloud-init script:** paste [`deploy/oracle/cloud-init.yaml`](https://github.com/Slok9931/OpenAnalyst/blob/main/deploy/oracle/cloud-init.yaml).

"Out of capacity" means the region has no free servers at the moment. Try another availability domain, or again later.

About 10 minutes after it starts, open `https://<ip-with-dashes>.sslip.io`. For the address `203.0.113.7`, that is `https://203-0-113-7.sslip.io`.

If you did not use the script in step 5, run it over SSH:

```bash
ssh -i <private key> ubuntu@<ip>
curl -fsSL https://raw.githubusercontent.com/Slok9931/OpenAnalyst/main/deploy/oracle/setup.sh -o setup.sh
sudo bash setup.sh
```

## 4. Close registration

Anyone who finds the address can create an account. Create yours, then on the server:

```bash
cd /opt/openanalyst
sudo sed -i 's/^REGISTRATION_ENABLED=.*/REGISTRATION_ENABLED=false/' .env
sudo docker compose up -d
```

There is no limit on how much one account can upload, so leave it closed unless you want visitors.

## Use your own domain

Create an `A` record that points to the server, set `SITE_ADDRESS=example.com` in `/opt/openanalyst/.env`, and run `sudo docker compose up -d`.

## Look after it

| Task | Command, in `/opt/openanalyst` |
|---|---|
| Update to the newest version (makes a backup first) | `sudo bash deploy/oracle/setup.sh` |
| See what is running | `sudo docker compose ps` |
| Read the log | `sudo docker compose logs -f backend` |
| Move to a released version, and back if it fails | `sudo deploy/update.sh v1.0.0` ([more](releasing.md)) |
| Back up now | `sudo deploy/backup.sh` |
| Restore a backup | `sudo deploy/restore.sh 20261224-030000` |
| Check the app from outside | `deploy/smoke.sh https://<address>` (while registration is open) |

A backup is made every night, and seven are kept in `backups/`. They are on the same disk, so download them now and then with `scp`. Keep a copy of `.env` too: it holds the only copy of the secrets.

## What is off on a public server

Visitors could use these to make the server open connections of their choice, or to run code:

- importing from PostgreSQL and MySQL (Google Sheets works)
- models at an address the user enters, such as Ollama
- Python analysis

API keys stay in each visitor's browser and are sent with each question. They are never saved on the server.
