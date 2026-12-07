# Build and install the snap

The project uses uv for dependency resolution, development, Python artifacts and
the Snapcraft build. `uv.lock` is the shared dependency record. The snap is an
amd64/core24, strictly confined development package. Its name is
`nexo`; no Snap Store name has been registered or release published.

## Build from a checkout

Install uv and Snapcraft 9.2 or newer on a Linux build workstation with a working
LXD build provider. Configure that provider using the
[Snapcraft LXD instructions](https://documentation.ubuntu.com/snapcraft/stable/how-to/select-a-build-provider/).
Then run from the repository root:

```sh
uv sync --locked
uv run --locked python -m unittest discover -s tests -v
uv run --locked ruff check lab_fabric tools tests
uv lock --check
uv build
tools/build-snap --use-lxd
```

`uv build` writes a wheel and source archive under `dist/`. `tools/build-snap`
builds a fresh source archive, extracts it to a temporary directory, and invokes
Snapcraft there. The resulting `.snap` is written back to `dist/`. Use this
wrapper rather than running Snapcraft against a working lab checkout containing
`.private/` or downloaded sources. Temporary build source is removed on exit.
Snapcraft-managed build instances and caches follow Snapcraft's own lifecycle.

The source archive includes the package, lockfile, recipe, documentation, examples,
tests and selected delivery tools. It excludes private lab state, evidence,
third-party source checkouts and local environments. The snap contains runtime
Python dependencies, the CLI, SSH client tools, documentation and a
sanitized example. Development and plotting dependencies are not installed in it.

The recipe uses the [Snapcraft uv plugin](https://ubuntu.com/docs/snapcraft/9/reference/plugins/uv_plugin/).
It checks that the lockfile matches project metadata and uses the plugin's frozen,
non-editable runtime installation. OS packages and the base follow Ubuntu/Snapcraft
repositories; the build is not claimed to be bit-for-bit reproducible.

## Install a locally built snap

Copy the artifact to an amd64 workstation with snapd, then run:

```sh
sudo snap install --dangerous ./nexo_0.1.0_amd64.snap
sudo snap connect nexo:ssh-keys
nexo --help
```

`--dangerous` permits installation of the locally built, unsigned artifact; it
does not disable strict confinement. The `ssh-keys` interface is a deliberate
manual connection that permits reading SSH configuration and keys. The `home`
and `network` interfaces provide project-file access and outbound connectivity.
The snap does not request local network administration privileges.

Use a normal, non-hidden project directory under your home directory:

```sh
mkdir -p ~/lab-projects/demo
cd ~/lab-projects/demo
cp /snap/nexo/current/usr/share/nexo/examples/topology.yaml lab.yaml
nexo plan lab.yaml
```

Edit documentation addresses before any remote operation. Keep the same working
directory for a lab: `.private/known_hosts` is
relative to it. `home` confinement does not grant arbitrary system paths or
hidden top-level home directories. SSH keys referenced outside the permitted
home/SSH locations require a supported accessible location.

Follow the [usage guide](usage.md), replacing its `uv run --locked nexo`
prefix with `nexo` when using the snap. Operator machines do not need uv or
a separate Python environment to run the snap. The snap's bundled documentation
is under `/snap/nexo/current/usr/share/nexo/docs/`.

## Workstation access

Run sshuttle outside the snap when workstation browser/API access is needed:

```sh
uv tool install sshuttle
sshuttle -r ubuntu@test-node 10.231.100.0/24 10.231.106.0/24
```

Replace the hostname and CIDRs for your reservation. sshuttle manages its own
workstation firewall rules and asks for local sudo as needed; the Nexo snap only
needs SSH client access. See [remote access](remote-access.md).

## Delivery checks

Before handing an artifact to another operator:

1. Run the unit, documentation and import-safety tests through uv.
2. Inspect the source and snap file lists for unexpected private or lab-specific
   artifacts.
3. Install in an isolated snapd environment and verify help, local planning and
   dry-run operations.
4. Verify confined SSH and fabric lifecycle operations with disposable endpoints
   before claiming remote lifecycle support under confinement.

Do not equate local planning smoke tests with a successful remote apply, rollback,
reboot or OpenStack acceptance run. Record the checks actually performed with
that artifact. Store publication, a stable channel and support for additional
architectures are separate release actions.

### Host compatibility observation

An Ubuntu 24.04 LXD container sharing a `7.0.0-44-generic` host kernel emitted
invalid VXLAN JSON from `iproute2 6.1.0-1ubuntu6.4`: unquoted `fan-map` text
appeared in `ip -j -d link` output. Apply failed and rolled back. The same
iproute2 version produced valid VXLAN JSON in an Ubuntu 24.04 VM using its own
`6.8.0-147-generic` kernel. The exact upstream cause has not been established;
do not assume containers with newer shared kernels are supported by this result.

The default-route guard ignores the `expires` countdown on router-advertised
routes. All other reported route properties remain part of its comparison.
This prevents normal IPv6 lifetime changes from falsely triggering rollback.
Unchanged networkd files retain both their original inode and modification time
across systemd daemon reload and Netplan generation, so networkd does not interpret
regeneration alone as a reason to reconfigure an existing NIC.
