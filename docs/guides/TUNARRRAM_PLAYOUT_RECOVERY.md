# TunarrRAM retired

TunarrRAM is retired. StreamTV caches YouTube and related media on the SSD:

`/Volumes/SSD Storage/StreamTV-media-cache`

`com.streamtv.ssd-cache-heal` keeps a 30 GB cap and a 15 GB free floor.

## Current checks

```bash
df -h "/Volumes/SSD Storage"
du -sh "/Volumes/SSD Storage/StreamTV-media-cache"
```

## Parked tooling

The former heal and verify scripts are in `parked/tunarr-ram/`. Do not reinstall
`com.streamtv.tunarr-ram-heal` or `com.tunarr.ramdisk`.

Historical Issues 40, 48, and 52 describe the old 2 GiB RAM disk. They are not
the current recovery path.
