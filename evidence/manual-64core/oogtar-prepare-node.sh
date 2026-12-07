#!/bin/bash
[ $(lsb_release -sc) != 'noble' ] && { echo 'ERROR: Sunbeam deploy only supported on noble'; exit 1; }

# ⚠ Node Preparation for OpenStack Sunbeam ⚠
# All of these commands perform privileged operations
# please review carefully before execution.
USER=$(whoami)

if [ $(id -u) -eq 0 -o "$USER" = root ]; then
    cat << EOF
ERROR: Node Preparation script for OpenStack Sunbeam must be executed by
       non-root user with sudo permissions.
EOF
    exit 1
fi

# Check if user has passwordless sudo permissions and setup if need be
SUDO_ASKPASS=/bin/false sudo -A whoami &> /dev/null &&
sudo grep -r $USER /etc/{sudoers,sudoers.d} | grep NOPASSWD:ALL &> /dev/null || {
    echo "$USER ALL=(ALL) NOPASSWD:ALL" > /tmp/90-$USER-sudo-access
    sudo install -m 440 /tmp/90-$USER-sudo-access /etc/sudoers.d/90-$USER-sudo-access
    rm -f /tmp/90-$USER-sudo-access
}

# Ensure parallel instances of snaps is enabled
if [ "$(sudo snap get system experimental.parallel-instances 2>/dev/null)" != "true" ];
then
    sudo snap set system experimental.parallel-instances=true
    # Force recrate the snap sandbox LP#2139363
    sudo /usr/lib/snapd/snap-discard-ns openstack
    sudo snap restart openstack
fi

# Ensure dependency packages are installed
for pkg in openssh-server curl sed; do
    dpkg -s $pkg &> /dev/null || {
        sudo apt install -y $pkg
    }
done

# Add $USER to the snap_daemon group supporting interaction
# with the sunbeam clustering daemon for cluster operations.
sudo usermod --append --groups snap_daemon $USER

# Generate keypair and set-up prompt-less access to local machine
[ -f $HOME/.ssh/id_ed25519 ] || ssh-keygen -f $HOME/.ssh/id_ed25519 -t ed25519 -N ""
cat $HOME/.ssh/id_ed25519.pub >> $HOME/.ssh/authorized_keys
ssh-keyscan -H $(hostname --all-ip-addresses) >> $HOME/.ssh/known_hosts

if ! grep -E 'HTTPS?_PROXY' /etc/environment &> /dev/null && ! curl -s -m 10 -x "" api.charmhub.io &> /dev/null; then
    cat << EOF
ERROR: No external connectivity. Set HTTP_PROXY, HTTPS_PROXY, NO_PROXY
       in /etc/environment and re-run this command.
EOF
    exit 1
fi

if grep -E -q 'HTTPS?_PROXY=' /etc/environment; then
    echo "Loading in current shell environment variables from /etc/environment"
    source /etc/environment
fi

# Ensure the localhost IPs are present in the no_proxy list
# both on disk and in the environment
if grep -E -q 'NO_PROXY=' /etc/environment; then
    echo "Ensuring all localhost IPs are in the no_proxy list"
    for ip in $(hostname -I); do
        if [ -z "$NO_PROXY" ]; then
            echo "NO_PROXY is not set in current shell"
            export NO_PROXY="$ip"
        else
            export NO_PROXY="$NO_PROXY,$ip"
        fi
        grep -E -q "NO_PROXY=.*$ip.*" /etc/environment             || sudo sed -E -i                 -e "s|^NO_PROXY=\"+(.*)\"+|NO_PROXY=\"\1,$ip\"|"                 -e "s|^NO_PROXY=\",|NO_PROXY=\"|"                     /etc/environment
    done
fi

# Connect snap to the ssh-keys interface to allow
# read access to private keys - this supports bootstrap
# of the Juju controller to the local machine via SSH.
# This also gives access to the ssh binary to the snap.
sudo snap connect openstack:ssh-keys

# Check Juju is already installed with correct version
if [ -n "$(command -v juju)" ]; then
    # Assumes that channels are in the format "<version>/<risk>"
    # Check the snap channel of installed Juju
    JUJU_VERSION=$(snap list juju --unicode=never --color=never |         grep juju |         awk '{print $2}')
    JUJU_REQ_VERSION=3.6

    # Check if installed Juju version is higher or equal to required version
    if dpkg --compare-versions $JUJU_VERSION lt $JUJU_REQ_VERSION; then
        echo "Sunbeam requires Juju version $JUJU_REQ_VERSION or higher."
        exit 1
    fi

    echo "Using existing Juju installation."
else
    # Install the Juju snap
    sudo snap install --channel 3.6/stable juju
fi

# Workaround a bug between snapd and juju
mkdir -p $HOME/.local/share
mkdir -p $HOME/.config/openstack

# Check the snap channel and deduce risk level from it
snap_output=$(snap list openstack --unicode=never --color=never | grep openstack)
track=$(awk -v col=4 '{print $col}' <<<"$snap_output")

# value for track will be either "<version>/<risk>" or "-"
version=$(cut -d'/' -f1 <<<"$track")
risk=$(cut -d'/' -f2 <<<"$track")

# if never installed from the store, the version is "-"
if [[ $version == "-" ]]; then
    version=2024.1
fi

# if never installed from the store, the channel is "-"
if [[ $track == "-" ]]; then
    risk="edge"
fi

sudo snap set openstack deployment.version=$version

if [[ $risk != "stable" ]]; then
    sudo snap set openstack deployment.risk=$risk
    echo "Snap has been automatically configured to deploy from"         "$risk channel."
    echo "Override by passing a custom manifest with -m/--manifest."
fi

# Hold the openstack snap to prevent unintended auto-updates
sudo snap refresh --hold openstack

