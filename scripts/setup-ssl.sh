#!/bin/bash
# TOGI SSL Certificate Setup Script
# Sets up Let's Encrypt SSL certificates with certbot

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}TOGI SSL Certificate Setup${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

# Check if domain is provided
if [ -z "$1" ]; then
    echo -e "${RED}Error: Domain name required${NC}"
    echo "Usage: ./scripts/setup-ssl.sh yourdomain.com"
    exit 1
fi

DOMAIN=$1
EMAIL=${2:-admin@$DOMAIN}

echo -e "${YELLOW}Domain: ${DOMAIN}${NC}"
echo -e "${YELLOW}Email: ${EMAIL}${NC}"
echo ""

# Check if running as root or with sudo
if [ "$EUID" -ne 0 ]; then
    echo -e "${YELLOW}This script requires root privileges. Requesting sudo...${NC}"
    exec sudo "$0" "$@"
fi

# Install certbot if not present
if ! command -v certbot &> /dev/null; then
    echo -e "${YELLOW}Installing certbot...${NC}"

    if command -v apt-get &> /dev/null; then
        # Ubuntu/Debian
        apt-get update
        apt-get install -y certbot
    elif command -v yum &> /dev/null; then
        # CentOS/RHEL
        yum install -y certbot
    else
        echo -e "${RED}Error: Unsupported package manager${NC}"
        echo "Please install certbot manually"
        exit 1
    fi

    echo -e "${GREEN}✓ Certbot installed${NC}"
else
    echo -e "${GREEN}✓ Certbot already installed${NC}"
fi
echo ""

# Webroot challenge: nginx must be RUNNING and serving /var/www/certbot
# (nginx/conf.d/togi.conf + the compose volume mount).
mkdir -p /var/www/certbot
if ! docker compose -f docker-compose.prod.yml ps nginx | grep -q "Up"; then
    echo -e "${RED}Error: nginx container is not running (webroot challenge needs it)${NC}"
    echo "First-ever cert (nginx cannot start without it)? Issue once with:"
    echo "  certbot certonly --standalone -d $DOMAIN --email $EMAIL --agree-tos -n"
    exit 1
fi

# Obtain certificate
echo -e "${YELLOW}Obtaining SSL certificate for ${DOMAIN}...${NC}"
echo "This may take a minute..."
echo ""

certbot certonly \
    --webroot -w /var/www/certbot \
    --non-interactive \
    --agree-tos \
    --email "$EMAIL" \
    -d "$DOMAIN"

if [ $? -eq 0 ]; then
    echo -e "${GREEN}✓ SSL certificate obtained successfully${NC}"
else
    echo -e "${RED}✗ Failed to obtain SSL certificate${NC}"
    echo ""
    echo "Troubleshooting:"
    echo "1. Ensure DNS A record points to this server's IP"
    echo "2. Ensure port 80 is open in firewall"
    echo "3. Wait a few minutes for DNS propagation"
    exit 1
fi
echo ""

# Reload nginx so it picks up the new cert (paths hardcoded in nginx/conf.d/togi.conf)
echo -e "${YELLOW}Reloading nginx...${NC}"
docker compose -f docker-compose.prod.yml exec -T nginx nginx -s reload
echo -e "${GREEN}✓ Nginx reloaded${NC}"
echo ""

# Set up auto-renewal cron job
echo -e "${YELLOW}Setting up automatic certificate renewal...${NC}"

CRON_CMD="0 0 1 * * certbot renew --quiet --deploy-hook 'docker compose -f $(pwd)/docker-compose.prod.yml restart nginx'"

# Check if cron job already exists
if crontab -l 2>/dev/null | grep -q "certbot renew"; then
    echo -e "${YELLOW}Cron job already exists${NC}"
else
    # Add cron job
    (crontab -l 2>/dev/null; echo "$CRON_CMD") | crontab -
    echo -e "${GREEN}✓ Auto-renewal cron job created${NC}"
fi
echo ""

# Test certificate
echo -e "${YELLOW}Testing SSL certificate...${NC}"
sleep 3

if curl -sSf https://$DOMAIN/health > /dev/null 2>&1; then
    echo -e "${GREEN}✓ SSL certificate is working!${NC}"
else
    echo -e "${YELLOW}Warning: Could not verify SSL certificate${NC}"
    echo "This is normal if the backend is not yet running"
fi
echo ""

# Show certificate info
echo -e "${YELLOW}Certificate details:${NC}"
certbot certificates -d "$DOMAIN"
echo ""

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}SSL Setup Complete!${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "${YELLOW}Next steps:${NC}"
echo "1. Verify HTTPS access: https://$DOMAIN"
echo "2. Certificate will auto-renew on the 1st of each month"
echo "3. Check renewal: certbot renew --dry-run"
echo ""
echo -e "${YELLOW}Certificate locations:${NC}"
echo "Fullchain: /etc/letsencrypt/live/$DOMAIN/fullchain.pem"
echo "Private key: /etc/letsencrypt/live/$DOMAIN/privkey.pem"
echo ""
