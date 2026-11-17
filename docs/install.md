# Installing Painterly

Painterly is a render engine for Blender 5.2.0 or later, packaged as a Blender extension. Each release publishes one
extension zip per platform on [GitHub Releases](https://github.com/m516/blender-painterly-render-plugin/releases), and a
Blender remote repository that lists them, so Blender can install Painterly and keep it up to date. Painterly is free
software (GPL-3.0-or-later). Each release also publishes two source archives: `painterly-<version>-source.tar.gz`, the exact tracked tree of the release's commit (including `third_party/` and `LICENSES/`), and `embree-<commit>-source.tar.gz`, the exact tree of the Embree 4.4.1 commit (tag v4.4.1) that the module links statically. The GCC runtime that the Linux module links is not in either archive; its licence is `LICENSES/GCC-exception-3.1.txt`.

| Platform | Blender's name | Release asset |
|---|---|---|
| Linux on x86-64 | `linux-x64` | `painterly-<version>-linux_x64.zip` |
| macOS on Apple silicon | `macos-arm64` | `painterly-<version>-macos_arm64.zip` |
| Windows on x86-64 | `windows-x64` | `painterly-<version>-windows_x64.zip` |

Each zip holds the add-on and the native module for its platform (the wheel `painterly_core`). No other platform is
supported; see [Platform notes](#platform-notes).

## Install from the remote repository

This is the recommended way: Blender then offers every new release as an update. The repository URL is

```
https://m516.github.io/blender-painterly-render-plugin/index.json
```

1. Open **Edit → Preferences**. Under **System → Network**, turn on **Allow Online Access**. Blender contacts remote
   repositories only while it is on.
2. Open **Get Extensions**. In its header, open **Repositories**, click **+** and choose **Add Remote Repository**.
3. Paste the URL into **URL**, all of it, including `index.json`. Blender reads the file at exactly that address, and the
   site has no page at its root.
4. Optionally turn on **Check for Updates on Startup**. Leave **Requires Access Token** off: the repository is public.
5. Click **Create**. Blender reads the repository at once and names it `m516.github.io`, after the URL's host.
6. In **Get Extensions**, search for "Painterly" and click **Install**. Blender lists only the zip for your platform. It
   downloads that zip from the GitHub Release and installs it only if its size and SHA-256 match the repository index.
7. In **Properties → Render**, set **Render Engine** to **Painterly**.

## Updates

- The repository always lists the newest release, and only that one.
- With **Check for Updates on Startup** on, Blender looks for a new release each time it starts. Otherwise, open the menu
  at the right end of the **Get Extensions** header (⌄) and choose **Refresh Remote**.
- When a new release is available, Painterly's row shows `<installed> → <new>` and an **Update** button. The
  **Installed** section offers **Update All**, and the header menu offers **Install Available Updates**.
- **Restart Blender after an update.** A running Blender cannot unload the native module of the previous version, and
  Painterly does not start with a native module whose version differs from its own.
- For a short while after a release is published, GitHub Pages may still serve the previous index, until its cached copy
  expires. If a release on GitHub is not offered yet, refresh again later.
- The repository offers no older versions. To go back to one, uninstall Painterly, then install that release's zip from
  disk (below). Blender offers no updates for a copy installed from disk. To return to the repository's copy, uninstall
  it and install Painterly from the repository again.

## Install from disk

Use this without online access, or to install a specific release.

1. On the release's page under [GitHub Releases](https://github.com/m516/blender-painterly-render-plugin/releases),
   download the zip for your platform and `SHA256SUMS`.
2. Optionally, check the download in the folder that holds both files:
   - Linux: `sha256sum --ignore-missing -c SHA256SUMS`
   - macOS: `shasum -a 256 --ignore-missing -c SHA256SUMS`
   - Windows (PowerShell): `Get-FileHash -Algorithm SHA256 painterly-<version>-windows_x64.zip`. Compare the hash with
     the zip's line in `SHA256SUMS`, ignoring letter case.

   On Linux and macOS the command prints `<zip>: OK`.
3. In **Edit → Preferences → Get Extensions**, open the header menu (⌄), choose **Install from Disk...** and select the
   zip.
4. In **Properties → Render**, set **Render Engine** to **Painterly**.

### First render

1. Set **Render Engine** to **Painterly** (see the install steps above), then press **F12**.
2. Painterly reads the scene in Blender's units by default: lights and emission are the ones you set in Blender. The
   **Units** setting in the render panel can switch to smallpaint's scale, where 255 is white and watts are emission.
3. The render properties header's preset menu has two smallpaint presets (SPEC §8):
   - **Smallpaint Reference** renders a scene built from Blender objects, such as the one SPEC §9 describes, with
     smallpaint's look. It sets the image chain to image, 50 passes, seed 0, smallpaint units, Scene Linear output,
     the diffuse gain to 0.1, the camera spiral frame, and a 400 × 400 image at 100 %. It leaves the
     **Smallpaint Reference Scene** checkbox off, so your objects and lights are the ones rendered.
     Its spiral frame is the camera's, so for the reference look put the camera object at the origin, unrotated, and turn
     on its **Smallpaint Camera** switch (Camera data properties → Painterly).
   - **Smallpaint Reference Scene (built-in)** sets the **Smallpaint Reference Scene** checkbox in the Film panel. That
     renders smallpaint's built-in GUI scene in place of your scene. It needs a square image, so set **Resolution X**
     and **Y** to the same value in **Output Properties → Format** first. Blender's default 1920 × 1080 is not square,
     and the render stops with that message. Its passes stay at the default.
   Both presets set the view and display settings described below.
   The preset also sets **Output** to Scene Linear and the scene's **View Transform** to **Raw** (ruling R7, 2026-11-16).
   The displayed image then equals smallpaint's PPM, and a float result (EXR) keeps values above 1. Blender's other
   display settings would change the displayed bytes, so the preset pins them too:
   - **Look** to **None** (`view_settings.look`): a look would be applied on top of the view. Blender 5.2.2 names the
     no-look value `None`. Setting the Raw view also clears the look in Blender 5.2.2, so the look is `None` even
     without this pin; the pin states the intent.
   - **Exposure** to 0 (`view_settings.exposure`): any other value scales the displayed values, and smallpaint's bytes
     are the unscaled ones.
   - **Gamma** to 1 (`view_settings.gamma`): any other value raises the displayed values to a power.
   - **Use Curves** off (`view_settings.use_curve_mapping`): the view's curves would reshape the displayed values.
   - **White Balance** off (`view_settings.use_white_balance`): a white balance would change the displayed pixels.
   - **Display Device** to **sRGB** (`display_settings.display_device`): the screen encodes with sRGB, the encoding
     smallpaint's PPM assumes. Another device, such as Display P3, changes what the screen shows. A saved file's bytes
     do not depend on it in Blender 5.2.2's Raw view.
   - **Dither** to 0 (`render.dither_intensity`): Blender's default of 1.0 adds noise to the 8-bit output, so the bytes
     would not be smallpaint's.
4. Painterly tells you about a problem in two places. A render that cannot start, such as a missing camera or a
   non-square reference render, stops with an error report pop-up in Blender. A node or world shader that
   Painterly does not support yet renders with a fallback and prints a warning to the system console: start Blender
   from a terminal to see it, or on Windows choose **Window → Toggle System Console**. Each warning names the node and
   says what to replace it with.

### Recreate the test render in Blender

The Painterly test render, `tests/data/reference/smallpaint_painterly.ppm`, can be rebuilt from Blender objects through
Blender's own interface. The steps below build smallpaint's GUI scene (SPEC §9). Its values are in camera-aligned axes
(SPEC §1, §9): each table point `(x, y, z)` is typed as the location `(y, −x, z)`, and each plane normal `(n_x, n_y, n_z)`
as `(n_y, −n_x, n_z)`. The table below is generated from `reference.REFERENCE_SCENE`, and its `cl` column is the diffuse
Color; mirror and glass ignore it.

1. Set **Render Engine** to **Painterly** (**Properties → Render**).
2. In the header of the **Film** panel, open the preset menu and choose **Smallpaint Reference**. Leave the
   **Smallpaint Reference Scene** checkbox off, so your objects and lights are the ones rendered. The older preset
   **Smallpaint Reference Scene (built-in)** renders smallpaint's own scene instead, so do not choose it here.
3. Delete the default objects (Cube, Light, Camera): select them in the Outliner and delete them.
4. Add the spheres and planes from the table. For ids 0 to 2, choose **Add → Mesh → UV Sphere**; for ids 3 to 8, choose
   **Add → Mesh → Plane**. In **Object properties → Painterly**, set **Shape** to **Sphere** or **Plane**. For a sphere,
   set **Radius** and the object's **Location**, and leave **Ghost** on. For a plane, set **Normal** and **Offset**; its
   location and rotation are ignored. Name each object with its id, for example `0 mirror`, so the table and the scene
   agree.
5. Add the light: **Add → Light → Point**. Set **Power** to 120 W, **Radius** to 0.5 and **Location** to (0, 1.9, −3).
   The light is a ghost sphere by default; **Light data → Painterly → Ghost** shows the flag.
6. Set the materials in the **Shader Editor**, giving each mesh object its own new material and deleting the default
   Principled BSDF. For id 0 (mirror), add a **Glossy BSDF**, set **Distribution** to **GGX**, **Roughness** to 0 and
   **Color** to white, and link its **BSDF** output to the **Surface** input of **Material Output**. For id 1 (glass), add
   a **Glass BSDF** the same way, with **Distribution** GGX, **Roughness** 0, **Color** white and **IOR** 1.5. For ids 2
   to 8 (diffuse), add a **Diffuse BSDF** whose **Color** is the table's `cl`, for example 4, 4, 12 for id 2. The diffuse
   gain of 0.1 comes from the preset.
7. Add the camera: **Add → Camera**, with **Location** (0, 0, 0) and **Rotation** (0, 0, 0). In **Camera data →
   Painterly**, turn on **Smallpaint Camera**. The camera follows the camera object, so moving it reframes the image;
   only the unrotated camera at the origin is bit-exact.
8. In **World** properties, unlink the world (the **X** beside its name), so no environment light is added.
9. Press **F12**.

| id | object | Location (x, y, z) | Radius | Normal | Offset | Material | cl |
|---|---|---|---|---|---|---|---|
| 0 | UV Sphere, Shape Sphere | (-0.75, -1.45, -4.4) | 1.05 | - | - | Glossy white (mirror) | (4, 8, 4) |
| 1 | UV Sphere, Shape Sphere | (2, -2.05, -3.7) | 0.5 | - | - | Glass white, IOR 1.5 | (10, 10, 1) |
| 2 | UV Sphere, Shape Sphere | (-1.75, -1.95, -3.1) | 0.6 | - | - | Diffuse, Color = cl | (4, 4, 12) |
| 3 | Plane, Shape Plane | - | - | (0, 1, 0) | 2.5 | Diffuse, Color = cl | (6, 6, 6) |
| 4 | Plane, Shape Plane | - | - | (0, 0, 1) | 5.5 | Diffuse, Color = cl | (6, 6, 6) |
| 5 | Plane, Shape Plane | - | - | (1, 0, 0) | 2.75 | Diffuse, Color = cl | (10, 2, 2) |
| 6 | Plane, Shape Plane | - | - | (-1, 0, 0) | 2.75 | Diffuse, Color = cl | (2, 10, 2) |
| 7 | Plane, Shape Plane | - | - | (0, -1, 0) | 3 | Diffuse, Color = cl | (6, 6, 6) |
| 8 | Plane, Shape Plane | - | - | (0, 0, -1) | 0.5 | Diffuse, Color = cl | (6, 6, 6) |
| 9 | Point lamp, Power 120 W, Radius 0.5 | (0, 1.9, -3) | - | - | - | none (point lamp) | - |

**Judging the result.** With these settings the render is designed to be bit-equal to smallpaint's oracle run with
`--halton exact` on the same scene, size and passes (SPEC §9, T1). `tests/blender_it/test_exact_reference_blend.py`
checks that: the render is bit-identical to the oracle at 64 px and 4 passes, and at 400 px and 50 passes. It is not
bit-equal to `smallpaint_painterly.ppm`, because the original program, the 2017 GUI build shipped in the 2018 archive,
drew that image with its own random numbers. Rendered for 1000 passes or more, the image converges toward the original.
The remaining differences sit mostly in the top rows, where the original program's OpenMP threads restarted their
sequence every pass (experiments 024 to 026).

### Demo scenes

The extension carries four demo scenes as a Blender asset library. Enabling the extension adds the library
**Painterly Demo Scenes** to your preferences, and disabling it removes that entry again; a library you added yourself is
never changed. To open a demo scene:

1. Open an **Asset Browser** (for example, switch an editor to it) and choose the library **Painterly Demo Scenes**.
2. Drag a scene into the open file, or right-click it and choose **Open Blend File**.

The scenes are in the catalog **Painterly/Demo Scenes**:

- **Smallpaint Reference (GUI)**: the SPEC §9 scene of the table above, built through the Blender interface, with the
  Smallpaint Reference preset.
- **Painterly Materials**, **Painterly Textures** and **Painterly Suzanne**: showcase scenes of the Painterly look, with
  the smallpaint bounce, rendered at 480 × 360 with 256 passes.

The **Smallpaint Reference** preset stays in the render preset menu; the library does not replace it.

### Supported nodes

Painterly evaluates these nodes in materials and in the world. A node outside this list makes its material (or the
world) fall back, with a warning that names it. Replace that node with one from the list.

| Group | Nodes |
|---|---|
| Output | Material Output (its Cycles target), World Output |
| Shaders | Principled BSDF, Diffuse BSDF, Glossy BSDF, Glass BSDF, Refraction BSDF, Transparent BSDF, Emission, Background, Mix Shader, Add Shader |
| Textures | Image Texture |
| Input | Texture Coordinate |
| Converters | Value, RGB, Math, Vector Math, Color Ramp, RGB Curves, Mapping |
| Layout | Group (node groups, with Group Input and Group Output, are expanded in place), Reroute, Frame |

Interactive viewport rendering, and nodes outside this list, are planned for v1.x.

## Uninstall

In **Get Extensions**, open the menu at the right end of Painterly's row (⌄) and choose **Uninstall**. To also remove
the repository and everything installed from it, select it under **Repositories**, click **−** and choose
**Remove Repository & Files**.

## Platform notes

- **Linux (`linux-x64`).** The native module runs on glibc 2.28 or later, the baseline of Blender's own Linux builds.
- **macOS (`macos-arm64`).** Apple silicon only. The native module is built for macOS 11.0 and later, and Blender's own
  system requirements apply as well. Intel Macs (`macos-x64`) are not supported: Blender does not list Painterly there,
  and it refuses the zip.
- **Windows (`windows-x64`).** x86-64 only; Windows on Arm (`windows-arm64`) is not supported. The C++ runtime is linked
  into the native module, so no Visual C++ Redistributable is needed.
- **All platforms.** Painterly renders on the CPU; there is no GPU support yet. It runs in the same Blender session as
  Cycles and EEVEE without sharing native libraries with them.
  [Experiment 005](../experiments/005-2026-10-08-native-coexistence/README.md) checked this on all three platforms.

## What Blender downloads

- The repository index, from GitHub Pages: `https://m516.github.io/blender-painterly-render-plugin/index.json`. Blender
  adds its platform, its version and its Python version to the address as a query string
  (`?platform=…&blender_version=…&python_version=…`); the static site ignores it.
- The zip for your platform, from the GitHub Release:
  `https://github.com/m516/blender-painterly-render-plugin/releases/download/v<version>/painterly-<version>-<platform>.zip`,
  where `<platform>` is `linux_x64`, `macos_arm64` or `windows_x64`. The index records each zip's size and SHA-256, and
  Blender checks both before it installs anything.

## Troubleshooting

| What you see | What to do |
|---|---|
| Painterly is not listed in **Get Extensions** | Check four things: **Allow Online Access** is on, the repository URL ends in `/index.json`, your platform is one of the three above, and Blender is 5.2.0 or later. Then choose **Refresh Remote** in the header menu. |
| "Online access required to check for updates" | Turn on **Allow Online Access** under **System → Network**. |
| "Archive size mismatch" or "Archive checksum mismatch" | The download differs from what the index records, so Blender refused it. Refresh and install again. If it persists, please open an issue: a release asset and the index disagree. |
| "This platform (…) isn't one of (…)" when installing from disk | The zip is for another platform. Download the zip for yours. |
| Painterly fails to load right after an update | Restart Blender (see [Updates](#updates)). |
