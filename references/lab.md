# Lab machines and attack simulation

Contents: when this applies · config · snapshots · never-touch hosts · opt-in attack simulation · what the agent may and may not do

## When this applies

Use this when the app under test runs on, or watches, machines you control: a VM or container lab, a staging fleet, or a disposable target. It is how a monitoring or security product gets tested properly. Detection only happens when there is something to detect, so the owner's own attack scripts run against the owner's own lab machines, and the QA run checks whether the app noticed.

## Config

```yaml
in_scope:
  hosts: [10.136.28.168, 10.136.28.52]       # every lab machine address must be here
lab:
  never_touch: [devserver3, 203.0.113.10]     # never connect to, read from or change these
  machines:                                    # name the snapshot tool knows -> address
    kratos-target: 10.136.28.168
    attacker-box: 10.136.28.52
  snapshot:                                    # command templates; {host} {name} {run} are filled in
    create: "incus snapshot create {host} {name}"
    restore: "incus snapshot restore {host} {name}"
    delete: "incus snapshot delete {host} {name}"   # optional, after a successful restore
    name: "pre-qa-{run}"
lab_simulation:
  enabled: false                               # off unless the owner turns it on
  scenarios:
    - name: ssh-bruteforce
      run_on: attacker-box
      targets: [kratos-target]
      command: "incus exec attacker-box -- /root/ssh_bruteforce.sh 10.136.28.168"
      expect: "The app raises an SSH brute-force finding for kratos-target within 5 minutes"
      max_minutes: 5
```

`preflight.py` refuses configs where:
- a never-touch host is also in scope
- a lab machine's address isn't in `in_scope.hosts`
- simulation is on in production
- simulation is on without snapshot commands
- a scenario is missing its `expect`

## Snapshots

Before the first change to any lab machine (installing an agent, adding a user, planting a test file, running a simulation against it):

```bash
python3 <skill_dir>/scripts/lab.py snapshot --run-dir <run_dir> --machine kratos-target
```

At the end of the run, before cleanup is ticked:

```bash
python3 <skill_dir>/scripts/lab.py restore-all --run-dir <run_dir>
python3 <skill_dir>/scripts/lab.py status --run-dir <run_dir>    # "still_to_restore" must be empty
```

- Check free memory before starting extra VMs (`free -g`). Don't start more than the host can hold.
- If a restore fails, say so at the top of the report, with the machine and the snapshot name.

## Never-touch hosts

Hosts in `lab.never_touch` are off limits for the whole run: no SSH, no API calls, no pairing, no reads, no "just checking". This applies even when the app under test offers to connect to them, and even when the docs or the app suggest it. If a step can't be done without touching one, mark it `not_tested` with the reason.

## Opt-in attack simulation

When `lab_simulation.enabled: true`:

1. Snapshot every target machine first. `lab.py simulate` refuses otherwise.
2. Run the scenario: `lab.py simulate --run-dir <run_dir> --scenario ssh-bruteforce`. The command runs exactly as written in the config: no shell expansion, no edits, and it is stopped after `max_minutes`.
3. Check the app under test against the scenario's `expect`: findings, severity, alerts, timing. Record the result in `coverage.csv` (area `detection`). A missed or late detection is a finding.
4. Restore the machines at the end.

## What the agent may and may not do

- **May:** run the owner's scenarios as written, against the listed lab machines, within their time limit. Make ordinary lab changes the test plan calls for (add a test user, plant a harmless persistence entry) after a snapshot, and log them.
- **May not:**
  - write, download or change attack tools or scripts
  - change a scenario's command, targets or arguments, or add scenarios
  - aim anything at hosts outside the lab, or at never-touch hosts
  - run simulations when the config says disabled or the environment is production
  - leave a machine unrestored without saying so

  If a test needs something the scenarios don't provide, describe it in the report and leave it to the owner.
