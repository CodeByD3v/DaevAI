# P1-D isolated Ubuntu supervisor setup

This procedure prepares an isolated guest for synthetic qualification.
Official execution stays closed. The approved limits are 128 MiB working
set, 512 MiB private commit, 512 MiB aggregate transient storage, 3 GiB
registry storage and 14,400 monotonic seconds.

## Host selection

The Windows Job working-set test exceeded the exact ceiling in each
qualification trial. Native Linux would avoid hypervisor setup but
requires an isolated Linux machine and dedicated volume. The local
Ubuntu VM gives the Windows workstation a pinned guest kernel and an
independent block device for XFS quotas. WSL2 would need separate proof
of its systemd, mount and hard-quota boundary, including that no
artifact or journal spills to a Windows path.

## Provision the virtual machine

Use Ubuntu Server 24.04 LTS amd64 and verify the ISO checksum. Enable
AMD virtualization in the Ryzen firmware if Windows reports it disabled.
Use 4 vCPUs, 4 GiB fixed RAM, a 40 GiB OS disk and a separate 16 GiB
virtual research disk. Allow at least 60 GiB free on the Windows host.
These are guest sizing choices. The worker has its own kernel limits.

- **VirtualBox:** create an Ubuntu 64-bit guest. Set processor and RAM
  under **Settings → System**. Attach the ISO and two different VDI files
  under **Settings → Storage**. Use NAT during installation.
- **VMware Workstation:** select **Create a New Virtual Machine**, Ubuntu
  64-bit, and customize cores and memory. Create the separate research
  VMDK through **VM Settings → Add → Hard Disk**. Use NAT while provisioning.

Install Ubuntu on the 40 GiB OS disk. Disable shared folders, guest
clipboard, drag and drop, USB pass-through and inbound port forwards.
Disconnect the guest NIC after dependency setup if the guest is solely
for qualification. Windows administration is required for hypervisor
setup, and guest sudo is required for devices, ACLs, quotas and system
units. The worker account is unprivileged.
[Ubuntu Server installation](https://documentation.ubuntu.com/server/tutorial/basic-installation/) ·
[Oracle VirtualBox setup](https://docs.oracle.com/en/virtualization/virtualbox/7.0/user/Introduction.html) ·
[Ubuntu on VMware Workstation](https://wiki.ubuntu.com/Run_an_Ubuntu_Desktop_virtual_machine_on_Windows_using_VMware_Workstation_Pro)

## Prepare the dedicated quota volume

```bash
sudo apt update
sudo apt install git python3 python3-venv python3-dev build-essential xfsprogs util-linux sqlite3
uname -a
stat -fc %T /sys/fs/cgroup
cat /sys/fs/cgroup/cgroup.controllers
lsblk -o NAME,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINTS,SERIAL
```

Expect `cgroup2fs` and a `pids` controller. Identify the new unmounted
16 GiB disk by size and controller identity. Formatting destroys
contents on the selected device. Run the format command only on the
confirmed new, empty research disk, using its exact by-id path.

```bash
study_device='/dev/disk/by-id/<exact-new-16-GiB-virtual-disk-id>'
lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS "$study_device"
sudo mkfs.xfs -L daevai_w10 "$study_device"
sudo install -d -m 0755 /mnt/w10
sudo mount -o uquota,nodev,nosuid,noexec "$study_device" /mnt/w10
findmnt -no SOURCE,FSTYPE,OPTIONS /mnt/w10

sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin w10-worker
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin w10-registry
sudo install -d -o root -g w10-worker -m 1770 /mnt/w10/ledger
sudo install -d -o w10-worker -g w10-worker -m 0700 /mnt/w10/scratch
sudo install -d -o w10-registry -g w10-registry -m 0700 /mnt/w10/registry-quota-test
sudo xfs_quota -x -c 'limit -u bhard=3g w10-registry' /mnt/w10
sudo xfs_quota -x -c 'limit -u bhard=512m w10-worker' /mnt/w10
sudo xfs_quota -x -c 'state -u' /mnt/w10
sudo xfs_quota -x -c 'report -u -b' /mnt/w10
```

Expect XFS on the dedicated mount, user accounting and enforcement on,
and the two distinct hard limits. If mounting from `/etc/fstab`, use
the filesystem UUID with the same options and repeat these checks after
reboot. Verify the canonical mount and ancestor paths and reject
symlinks, unexpected submounts and changes during a run.

The main database is owned by `w10-registry`. The worker creates the
adjacent SQLite rollback journal and all workspace and artifact files.
The sticky ledger parent prevents the worker from unlinking or
replacing the other UID's database. Confirm exact ownership and all
write paths, including stdout spooling. XFS limits allocated blocks.
Any change from the approved storage metric to allocated-block
accounting requires explicit owner approval.
[XFS quota behavior](https://man7.org/linux/man-pages/man8/xfs_quota.8.html)

## Install the pinned source

Use the owner's authorized read-only Git access in the guest. Ensure
the worker cannot write to the checkout or virtual environment.

```bash
sudo git clone --branch codex/p1d-walk-forward-robustness https://github.com/CodeByD3v/DaevAI.git /opt/daevai
cd /opt/daevai
sudo git checkout --detach '<reviewed-application-sha>'
git -c safe.directory=/opt/daevai rev-parse HEAD
sudo python3 -m venv /opt/daevai/.venv
sudo /opt/daevai/.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -VV
.venv/bin/python -m pip freeze --all
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests/test_p1d_linux_supervisor.py

sudo .venv/bin/python -B -c 'from pathlib import Path; from research.registry import Registry; Registry(Path("/mnt/w10/ledger/preflight.sqlite"), max_bytes=3 << 30)'
sudo chown w10-registry:w10-worker /mnt/w10/ledger/preflight.sqlite
sudo chmod 0660 /mnt/w10/ledger/preflight.sqlite
sudo stat -c '%d %i %u %g %n' /mnt/w10/ledger/preflight.sqlite
```

Capture the interpreter and resolved dependency versions. Ubuntu's build
may differ from the checked Windows runtime. Reproduce the frozen
comparisons and independent numerical witnesses in the guest. Keep
credentials and real datasets out of the worker and retained logs.

## Run the synthetic supervisor stage

The [Linux preflight tool](../../tools/p1d_linux_supervisor.py) renders
an owner-installed systemd service and checks its actual UID, cgroup,
single task, hard address-space limit, oversize allocation refusal and
cold runtime import. The registered resident-memory ceiling must
remain enforced. A 128 MiB total address-space cap is a conservative
feasibility test and needs pinned-kernel verification of initial and
special mappings before it can supply a proof. A plain Linux cgroup
`memory.max` uses a different accounting basis and can transiently
exceed its setting.

```bash
cd /opt/daevai
.venv/bin/python -B -m tools.p1d_linux_supervisor render --checkout /opt/daevai --python /opt/daevai/.venv/bin/python --volume /mnt/w10 \
  | sudo tee /etc/systemd/system/daevai-w10-synthetic-preflight.service >/dev/null
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/daevai-w10-synthetic-preflight.service
sudo systemctl start --wait daevai-w10-synthetic-preflight.service
sudo systemctl show daevai-w10-synthetic-preflight.service -p Result -p ExecMainStatus
sudo journalctl -u daevai-w10-synthetic-preflight.service -b -o cat --no-pager
```

Success reports one task, 134,217,728 bytes, `ENOMEM` on the oversized
mapping, runtime and code commitments, and `official_admission: false`.
A failed cold import or workload entry means the candidate fails this
conservative feasibility stage. Preserve the exact error and keep the
host unqualified. Reinterpreting the memory contract requires approval.

Next test actual inference feasibility, still with engineering inputs.

```bash
cd /opt/daevai
sudo -u w10-worker env OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 TMPDIR=/mnt/w10/scratch \
  prlimit --as=134217728:134217728 -- /opt/daevai/.venv/bin/python -B -m tools.benchmark_p1d --worker inference
```

Retain the result or failure. Positive inference is feasibility
evidence. Repeat the bounded nine-scenario engineering pilot and full
resource matrix under the selected native supervisor and enrolled
synthetic ledger before projecting any official reservation.
[Linux resource limits](https://man7.org/linux/man-pages/man2/getrlimit.2.html) ·
[Kernel memory semantics](https://docs.kernel.org/admin-guide/cgroup-v2.html#memory-interface-files) ·
[systemd execution controls](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html) ·
[systemd resource controls](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html)

## Exercise native refusal and recovery

After verifying the quotas, check refusal above each hard boundary
with disposable files. A quota error is required. A permission or
out-of-space error does not prove the quota.

```bash
check_quota() {
  sudo -u "$1" /usr/bin/python3 - "$2" "$3" <<'PY'
import errno
import os
import sys
import tempfile

with tempfile.TemporaryFile(dir=sys.argv[1]) as target:
    try:
        os.posix_fallocate(target.fileno(), 0, int(sys.argv[2]))
    except OSError as error:
        if error.errno != errno.EDQUOT:
            raise
        print("EDQUOT", sys.argv[1], sys.argv[2])
    else:
        raise SystemExit("oversized allocation unexpectedly succeeded")
PY
}
check_quota w10-worker /mnt/w10/scratch 536875008 || exit 1
check_quota w10-registry /mnt/w10/registry-quota-test 3221229568 || exit 1
if sudo systemd-run --unit=daevai-w10-deadline-fixture --wait --service-type=exec \
  --property=User=w10-worker --property=RuntimeMaxSec=2s \
  --property=KillMode=control-group --property=KillSignal=SIGKILL /usr/bin/sleep 600; then
  printf '%s\n' 'Deadline fixture unexpectedly succeeded' >&2
  exit 1
fi
test "$(systemctl show daevai-w10-deadline-fixture.service -p Result --value)" = timeout || exit 1
sudo systemctl show daevai-w10-deadline-fixture.service -p Result -p ExecMainCode -p ExecMainStatus -p MainPID
```

Expect two `EDQUOT` lines and the dummy unit to report `Result=timeout` and `MainPID=0`.
The actual qualification must additionally exercise child-creation refusal,
quota refusal while a real SQLite rollback journal coexists with
scratch, correct transaction rollback, attempted identity substitution,
abrupt supervisor death and restart. Bind and retain the mount/device,
two UIDs, registry inode, executable, programme and supervisor identity.
Include activation, terminal accounting and cleanup in a single
monotonic deadline. The unit's RuntimeMaxSec bounds the active service
lifetime only.

The current tool implements the synthetic feasibility stage.
`research/limits.py::require_official_host` remains fail-closed.
A positive official supervisor still needs an independently verified
native admission and enforcement path on the provisioned guest.
No Linux guest or official seeds were used for this checkpoint.
Official execution also requires the exact candidate, final
independent preflight and separate explicit owner authorization.

## Render and inspect the pinned official service

The local application checkpoint is `ae02bcb39ec456d3f3052fd64d02669c20d144c7`.
It provides the pinned launcher, registry recovery lock, hard programme
budget ceiling and terminal artifact commitment. The live native admission
function currently refuses all hosts. Treat the service template as a
staging preview. Activation requires an implemented hard-limit boundary,
successful native qualification, independent preflight and separate
explicit owner compute authorization.

The Windows verification used CPython 3.11.9, NumPy 2.4.6, pandas 3.0.6,
Pydantic 2.14.1 and psutil 7.2.2. Disposable checks also used SQLAlchemy
2.1.5, asyncpg 0.32.0, Alembic 1.20.0 and PostgreSQL 18.6. Record the
Ubuntu kernel, interpreter, resolved distributions and runtime hash
before comparing any result. Linux dependency and ABI parity remain
qualification requirements.

An owner initializes the local SQLite ledger with the reviewed revision
before binding the deployment. The constructor creates the additive
research-ledger tables. Keep an independently controlled deployment record
and pin. The worker needs only read access to that record and access to the
bound ledger directory for SQLite. The directory's sticky bit, ledger
ownership, root-owned input configuration and read-only checkout are part
of custody.

```bash
cd /opt/daevai
test "$(git rev-parse HEAD)" = ae02bcb39ec456d3f3052fd64d02669c20d144c7 || exit 1
sudo install -d -o root -g root -m 0755 /etc/daevai
sudo /opt/daevai/.venv/bin/python -B - <<'PY'
from pathlib import Path
from research.registry import Registry
from research.deployment import deployment_record

ledger = Path('/mnt/w10/ledger/official.sqlite')
Registry(ledger, max_bytes=3 << 30)
pin = Path('/etc/daevai/w10-deployment.json')
with pin.open('xb') as output:
    output.write(deployment_record(ledger, ledger.parent, 'official-controls', 3 << 30))
PY
sudo chown w10-registry:w10-worker /mnt/w10/ledger/official.sqlite
sudo chmod 0660 /mnt/w10/ledger/official.sqlite
sudo chmod 0644 /etc/daevai/w10-deployment.json
sha256sum /etc/daevai/w10-deployment.json

programme='<exact-enrolled-official-programme-id>'
programme_sha256='<independently-reviewed-programme-sha256>'
deployment_sha256='<independently-pinned-deployment-record-sha256>'
.venv/bin/python -B -m tools.p1d_linux_supervisor render-official \
  --checkout /opt/daevai --python /opt/daevai/.venv/bin/python --volume /mnt/w10 \
  --programme "$programme" --programme-sha256 "$programme_sha256" \
  --deployment-sha256 "$deployment_sha256" > /tmp/daevai-w10-official.service
sudo systemd-analyze verify /tmp/daevai-w10-official.service
```

On a synthetic candidate ledger, the installed worker should first match
the exact programme and deployment pins through `status`. `preflight`
has no reservation effect. On this checkpoint an otherwise valid ledger
reaches `control_supervisor_unqualified`. A copied registry fails
`deployment_identity_mismatch`, and a mismatched programme fails
`control_programme_unregistered`. The disposable tests verify these
results without opening official seeds.

```bash
binding=(--registry /mnt/w10/ledger/official.sqlite
         --deployment /etc/daevai/w10-deployment.json
         --deployment-sha256 "$deployment_sha256"
         --programme "$programme" --programme-sha256 "$programme_sha256")
sudo -u w10-worker .venv/bin/python -B -m tools.p1d_official_controls status "${binding[@]}"
sudo -u w10-worker .venv/bin/python -B -m tools.p1d_official_controls preflight "${binding[@]}"
```

Rehearse installation, timeout, quota, identity checks and recovery on
an unrelated disposable ledger before admitting the real one. Run the
engineering workloads using distinct enrolled engineering ledgers and
an empty output directory.

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 \
  .venv/bin/python -B -m tools.benchmark_p1d --out '/mnt/w10/scratch/<fresh-engineering-directory>' \
  --workloads small-snapshot joint-arm inference controls-pilot overflow stochastic-controls-pilot representative \
  --repeats 2
```

Run the full matrix in separately provisioned engineering storage with
the workload-specific caps. The representative bundle and its verified
copy need independent engineering storage. The official service's 512 MiB
transient envelope is for the enrolled control programme.

After native admission and specific owner compute authorization, a future
qualified candidate uses the reviewed installed unit and one start. The
following commands describe the conditional handoff. No such execution
has occurred. Never restart a reserved or interrupted programme.

```bash
sudo install -o root -g root -m 0644 /tmp/daevai-w10-official.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start --wait daevai-w10-official.service
sudo systemctl show daevai-w10-official.service -p Result -p ExecMainStatus -p MainPID
sudo -u w10-worker .venv/bin/python -B -m tools.p1d_official_controls status "${binding[@]}"
sudo -u w10-worker .venv/bin/python -B -m tools.p1d_official_controls adjudicate "${binding[@]}"
```

Completion requires 5,400 started and completed attempts, zero invalid or
unfinished attempts, a durable terminal artifact proof, and nine passing
screens. Interrupted execution preserves the one-shot reservation. Once the
enrolled worker has exited and the OS has released its lock, run
`sudo -u w10-worker .venv/bin/python -B -m tools.p1d_official_controls recover "${binding[@]}"`.
While the worker is live, expect `control_worker_busy`. Recovery never
makes the programme reusable.

## Decision needed for exact native enforcement

The accepted transient limit measures logical bytes while XFS hard quotas
charge allocated blocks. A sparse SQLite journal or scratch file can have
logical bytes beyond its charge. `RLIMIT_FSIZE` bounds one file per
process and also applies to the registry file. A shared limit low enough
to prove the entire transient envelope would constrain the allowed 3 GiB
registry. `RLIMIT_RSS` is ineffective on modern Linux. The provisional
`RLIMIT_AS` and `TasksMax=1` are conservative candidates for a combined
memory proof. Both the initial mappings and the runnable cold workload
must fit the approved exact resident cap, and the private-commit metric
must be witnessed on the pinned kernel.

Preserving the existing storage contract calls for an independently
reviewed native enforcement layer that mediates file growth for the
registry journal and the entire writable scratch namespace. Its admissible
operations must cover writes, truncation, sparse extents, temporary files,
renames and rollback. The supervisor must bind the proof to the mounted
device, boot, unit invocation, executable, approved deployment ledger,
runtime and programme, and enforce the same nonextendable monotonic
deadline through rollback and cleanup. An alternative based on physical
charges would change the measured quantity and would require separate
owner approval before implementation. No replacement limits are selected.
[XFS quota semantics](https://man7.org/linux/man-pages/man8/xfs_quota.8.html) ·
[SQLite journal limit](https://sqlite.org/pragma.html#pragma_journal_size_limit) ·
[Linux resource limits](https://man7.org/linux/man-pages/man2/getrlimit.2.html)
