# K020: An encrypted backup, restored as practice every week

Date: 2026-12-31. Status: accepted.

## Context
The nightly backup was a folder of plain files. It held the agent's sign-in, the tunnel's credentials and every
app's data, so it could only go to a disk as private as the box, and only to a filesystem that keeps owners and
modes. Restoring was a page of steps to do by hand, and nothing ever tried it.

## Decided
- **restic, from Ubuntu's own packages.** Every copy is encrypted and only changed data is sent. The place can
  be a folder on any disk, another computer over SSH, or an S3-compatible bucket.
- **One recovery key, made on the box and kept by the owner.** It is shown in a terminal only, and its last
  group is typed back. The agent asks the owner to run `opsbox-backup setup` themselves.
- **A copy counts once it has been read back.** Once a week the index and a tenth of the data are read, and every
  database is restored into a scratch folder and checked. The owner's phone hears of a failure once, and it is said
  again each night until a phone has it.
- **What is missing is a failure.** Every Postgres service dokku knows must give a dump, and one that does not is counted while the
  rest is copied. The box remembers which copies are at its place: an empty place, or other copies there, stops the run.
- **Restoring is a command.** `restore <app>` keeps what was there and goes back to it if the app's page stops
  answering or the restore is cut off. `restore <app> --as <name>` runs the copy beside the live app. `restore-box` fills a new computer
  and ships each app at the commit that was live. What it replaces is kept, each time in a folder of its own.
- **A SQLite or Postgres database is copied by its own tools**, as before, and the live file stays out.
- **An app's settings go out and in through dokku** (`config:export`, `config:import`). dokku moved the file they
  are in, so the earlier backup, which read the file, had stopped holding them.

## Consequences
- A box that already had a backup folder carries on in it with encrypted copies. Its dated folders are left as they are, and
  the doctor waits until the owner has kept the key.
- Without the key the copies are lost. There is no other way in.
- The key is on the box for the nightly run, readable by root.
- Works with restic 0.12 (Ubuntu 22.04) and later. `tools/test_backup.sh` covers it with a real restic.
