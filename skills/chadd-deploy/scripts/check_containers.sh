#!/bin/bash
# check_containers.sh <server_ip>
SERVER_IP=$1
if [ -z "$SERVER_IP" ]; then
  echo "Usage: $0 <server_ip>"
  exit 1
fi
ssh -i /root/.ssh/calypso_rsa -o StrictHostKeyChecking=no root@$SERVER_IP \
  "docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'"
