# Production provenance and render notes

## Source world audit

The supplied `World1` contains six converted Java Anvil `.mca` region files plus five original Alpha-era `.mcr` McRegion files. I scanned all six `.mca` files (2,601 chunk records, 1,089 with populated `WORLD_SURFACE` maps) and all five `.mcr` files (594 original legacy chunk records; bounds chunk X −14 to 10, chunk Z −33 to 4). The original `.mcr` chunks are the source of the set: the render builder now prefers them and maps the stored legacy block IDs/metadata directly to voxel materials. No landscape is generated to fill gaps.

The original chunk containing the saved player near (5, −299) has 256/256 surface-height samples matching its converted `.mca` counterpart. Within the 90-chunk render crop, 61 additional converted chunk heightmaps match exactly; 29 differ slightly (mostly 1–2 blocks, one up to 9). That comparison is why production now uses the preserved `.mcr` data rather than the converted modern region for the cinematic.

Structure starts recorded across the full converted world include 15 mineshafts, three shipwrecks, one ocean monument, two cold ocean ruins, and one buried treasure. These are actual saved/generated structure records, not visual claims that each was imported into the scene. No village, mansion, or fortress start was found. The player's saved area is a genuine grassy, wooded shoreline; that is the chosen filming locale for the scene. The project imports a local 160×124-block horizontal window around it (90 original chunks), not the entire 594-chunk `.mcr` world, and does not invent a house or castle.

A Google Drive search for the exact name `sound.zip` returned 0 files. Audio uses original synthesized filtered-air/tonal beds and grass-step recordings extracted from the differently named `SoundPack.zip`. This does not satisfy or prove the brief's exact `sound.zip` requirement. Five step files and the synchronized cue sheet are preserved in `production/assets/audio/` and `production/reports/audio_cues.csv`. Redistribution/licensing status of the alternate archive has not been independently established. No dialogue, narration, or voice is used.

## YouTube render configuration

- Blender scene is configured for **native 2560×1440**, 60 fps, 16:9, 3,480 frames / 58 seconds. Camera and character animation keyframes are sampled at 60 fps.
- Output pipeline is configured for H.264 High Profile, yuv420p, Rec.709 tags, 32 Mb/s target video bitrate, AAC 320 kb/s 48 kHz stereo. No resize/upscale filter is used.
- The current sandbox exposes only two CPU threads and Cycles CPU rendering. A representative native 2560×1440 frame at 2 samples with denoising took **50.24 seconds** on this sandbox's two CPU threads. Linear estimate for 3,480 frames is about **48.6 hours**, before failures/retries, encoding and QA. To preserve the exact requested resolution while staying within the 17 GB free-disk limit, a resumable native render is running in 120-frame batches, encoding each batch to H.264 transport-stream segments and deleting temporary PNGs. The render has started but is not complete. No final MP4 or GitHub Release exists yet.
- The final encode must be checked with FFprobe, decoded end-to-end, and sampled visually/audio-wise before publication. Never create a release from previews, a 960×540 render, or an upscaled compromise.
