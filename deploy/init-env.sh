#!/usr/bin/env bash
# Create .env with new secrets. An existing file is never changed, because the database
# password in it is the only copy.
#   deploy/init-env.sh [address]     such as example.com; the default is http://localhost
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -e .env ]; then
  echo ".env exists and is kept."
  exit 0
fi
umask 077
cat > .env <<END
# The public address. A name gets HTTPS by itself.
SITE_ADDRESS=${1:-http://localhost}
SECRET_KEY=$(openssl rand -hex 32)
POSTGRES_PASSWORD=$(openssl rand -hex 24)
# Set to false once your own accounts exist, to stop strangers from signing up.
REGISTRATION_ENABLED=true
MAX_UPLOAD_MB=50
# Fill in both keys to sell Pro. See docs/payments.md.
RAZORPAY_KEY_ID=
RAZORPAY_KEY_SECRET=
RAZORPAY_WEBHOOK_SECRET=
END
echo "Created .env for ${1:-http://localhost}"
