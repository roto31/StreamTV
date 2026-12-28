# Olympics update stop report (2026-11-28)

The Mini update is stopped on 1988. 1998 and 1984 are installed. 1994, 1980, and 1992 have not been started. The guide was not rebuilt.

Host for the install: Mac Mini (`Mac-mini.local`, `192.0.2.1`), tree `/Volumes/SSD Storage 2/Development_working_Drive/StreamTV`. The Mac Studio was not used as the install target.

Package: `~/Downloads/olympics-update-all` on the Mini, run by `update_olympics.zsh`, which calls `install_olympics_channels.zsh` from `~/Downloads/olympics-channels.zip`. Order: 1998, 1984, 1988, 1994, 1980, 1992. Dry run first. Stop at the first `FAILED` line.

The installer does not create, delete, or renumber a channel, and it does not change the logo or restart StreamTV. It does replace that year’s YAML and schedule, import the channel, and reset that channel’s playout. Backups are under `/Volumes/SSD Storage 2/Development_working_Drive/StreamTV/_backup_olympics_<timestamp>/`.

## What is installed

| Games | State |
|---|---|
| 1998 | Installed. Channel id 25, name “1998 Nagano Winter Olympics”. Icon unchanged. 104 streams. |
| 1984 | Installed. Channel id 2, name “1984 Sarajevo Winter Olympics”. Icon unchanged. 266 streams. |
| 1988 | Not installed. The package file on disk was edited. The live channel was not. |
| 1994, 1980, 1992 | Not installed. Their package files were edited to remove duplicate links. The live channels were not. |

Backups for the two installs:

- 1998: `_backup_olympics_20261128-224818`
- 1984: `_backup_olympics_20261128-224956`

An earlier 1998 attempt, `_backup_olympics_20261128-224136`, wrote files and then the import failed. The later install replaced those files.

To roll one installed Games back, copy `channels_generated_YEAR.yaml`, `unified/YEAR.channel.yaml`, and `schedules/YEAR.yml` from that backup over the live files. Restore `streamtv.db` only while StreamTV is stopped. No rollback was run.

## Every stop, in order

### 1. The first shell was the Studio

Hostname `roto1231-MS-JKMGJF03PD`, addresses `192.0.2.1` and `192.0.2.1`. Nothing was unpacked there. Work continued over SSH to `streamtv-macmini`.

### 2. 1998 dry run failed validation

StreamTV requires `broadcast_date` as `YYYY-MM-DD`. The package had `1998-02` and `1998` on break, encore, and long-reel items whose notes said the exact day was unknown. The same kind of partial date was in every year:

| Year | Partial dates |
|---|---|
| 1998 | 12 |
| 1984 | 18 |
| 1988 | 24 |
| 1994 | 37 |
| 1980 | 16 |
| 1992 | 14 |

Those were filled in both the channel file and the unified file.

- A month became the 1st of that month.
- A Games year became opening day: 1980-02-13, 1984-02-08, 1988-02-13, 1992-02-08, 1994-02-12, 1998-02-07.
- The 1979 Bell promo became `1979-01-01`.

After that, all six channel and schedule files validated.

### 3. StreamTV stopped answering, several times

`http://127.0.0.1:8410/health` returned HTTP 000, so the dry run stopped at “Server did not answer.” The log still said `Uvicorn running on http://0.0.0.0:8410`.

A 2-second sample of that process was entirely inside a SQLite commit: the asyncio loop, then `sqlite3` commit, then `fsync` of `streamtv.db` and `streamtv.db-wal` on `/Volumes/SSD Storage 2`. That volume is an external USB SSD. While `fsync` does not return, the process holds no listen socket and cannot accept a health check. `kill` and `kill -9` do not remove a process in that state. The LaunchAgent then started more copies, and those copies blocked on the same database.

Port 65001 was sometimes already taken, so HDHomeRun discovery did not bind.

### 4. The server was still configured for a folder that is gone

The tree had moved from `/Volumes/Server Clone/Users/chris/StreamTV` to `/Volumes/SSD Storage 2/Development_working_Drive/StreamTV`. The running process looked for YouTube and Archive.org cookies in the old folder, so the Mini dashboard said those were not signed in.

The green “Signed in” dashboard that was opened was the Studio at `192.0.2.1`, not the Mini.

Live files were pointed at the new tree: `config.yaml` (YouTube, Archive.org, PBS, Tunarr export), the watchdog and heal scripts, the installer path check, and 88 virtualenv launchers that still called `venv-py315`. Old `update-backups` copies were left as they were. After a later start, the Mini reported YouTube and Archive.org signed in, using the cookie files in the new tree.

### 5. 1998 install failed on duplicate links

The dry run passed: 78 baseline links, validation passed, channel id 25 already existed. Import then returned HTTP 400.

StreamTV keeps one media item per video URL. Fragments are ignored, so two rows with the same YouTube or Archive.org link are rejected. 1998 had 23 repeated links (25 extra rows): the same video was listed as the program and again as a break (`__brk`) or a day-block copy.

The new YAML was written to disk before the import failed, so for a while the files and the database did not match. The later successful install replaced those files.

### 6. Duplicate links were removed in all six Games

The scheduled copy was kept. The extra break or library copy was removed.

| Year | Streams after removal |
|---|---|
| 1998 | 104 |
| 1984 | 266 |
| 1988 | 137, before the later URL swap |
| 1994 | 152 |
| 1980 | 89 |
| 1992 | 101 |

All six files validated with zero duplicate groups.

### 7. 1998 installed

Dry run passed again. Install passed. Icon check passed. Playout was reset. 58 channels before and after, same ids.

### 8. 1984 installed

Dry run passed (252 baseline links, 14 new). Install passed. Icon check passed.

### 9. 1988 dry run failed because two baseline links were gone

Step 5 requires every link in `olympics-channels.zip` to still be in the new file. These two were missing:

```
https://www.youtube.com/watch?v=UMQtYq3sYdk#ladies-sp
https://www.youtube.com/watch?v=rvjm5U7Be20#pairs-lp
```

The original update package had both. They were parked in “Unscheduled - 1988 duplicate coverage” so the link string would not be dropped. The duplicate cleanup removed them because StreamTV treats `#ladies-sp` and `#men-sp` as the same video, and `#pairs-lp` and `#pairs-sp` as the same video.

The script printed: `Do not install. Send me this list.`

### 10. Those two links were put on the schedule in place of the older copies

- Feb 16 pairs now uses `#pairs-lp` (`rvjm5U7Be20_pairs_lp`).
- Feb 24 ladies now uses `#ladies-sp` (`UMQtYq3sYdk_ladies_sp`).

The older `#pairs-sp` and `#men-sp` rows are gone. The file still validates and has no duplicate links. The dry run then failed the other way. The zip still contains the old links, so step 5 now says these are missing:

```
https://www.youtube.com/watch?v=UMQtYq3sYdk#men-sp
https://www.youtube.com/watch?v=rvjm5U7Be20#pairs-sp
```

The script again said not to install. 1988 was not installed. 1994, 1980, and 1992 were not started.

## The conflict that is still blocking 1988

Two rules disagree, and both are in force.

- `update_olympics.zsh` step 5 compares link text, including the `#` tag. The last imported zip has both tags for each video, so the new file must contain both `#men-sp` and `#ladies-sp`, and both `#pairs-sp` and `#pairs-lp`.
- StreamTV import ignores the `#` tag. Those pairs are one video. Two rows fail import with HTTP 400.

Keeping both tags passes the dry run and fails the import. Keeping only the new tag passes the import and fails the dry run. That is the current file. Keeping only the old tag also fails the dry run, on the two links that were named as the replacements.

## Ways to resolve each stop

**USB `fsync` stall.** Leave one `streamtv.main` process. Do not start another while one is stuck in disk I/O. `kill -9` will not reap it until the USB write finishes. If the drive keeps stalling, the database has to move off that USB SSD, or the drive has to be repaired, before more installs. The 1998 and 1984 installs ran only while health returned HTTP 200 in a few milliseconds.

**Partial dates.** Already filled. No further date change is required for import.

**Old Server Clone path.** Already remapped for the live config, scripts, and virtualenv launchers. The historical `update-backups` folders still mention the old path. They are not what the server reads.

**Program and break copies of the same link.** Already removed in all six years. The scheduled copy remains.

**1988 fragment tags.** One of these has to be chosen. None of them has been done.

1. Change step 5 so a baseline link may be absent when the same video remains under the replacement tag. Then the current file can install: `#pairs-lp` and `#ladies-sp` stay, `#pairs-sp` and `#men-sp` stay out.
2. Put both tags back in the file, as the original package did, and change the import rule so a `#` tag does not make a second media item. Both the dry run and the import can then pass. Both rows would exist. That does not match “the new link replaces the old one.”
3. Leave the file as it is and install with the script’s own refusal overridden. That is the same outcome as option 1, without changing the script, and it breaks the rule that a `FAILED` line stops the run.

1994, 1980, and 1992 are still waiting on a passing 1988 dry run. Their duplicate copies are already removed. Their dry runs have not been run since that edit, so they can still fail their own baseline checks.
