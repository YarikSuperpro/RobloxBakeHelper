# Roblox Bake Helper

**Prepare a texture channel, bake it, and get your original materials back.**

A small Blender add-on for baking **Color, Roughness, Metal, Normal and Emission** maps for Roblox assets. No manual disconnecting and rebuilding material graphs between maps.

Created by **@Yarik_superpro** for the [Operation SCP](https://operationscp.com/) asset workflow.

## What it does

- Separate **Prepare** buttons for the five supported maps.
- A convenient **Bake** button with automatic material restoration enabled by default.
- A manual **Restore** button.
- Supports self-baking and **Selected to Active** projection.
- Handles multiple materials on one object and ignores unused empty material slots.
- Supports directly connected Principled BSDF and standalone Emission shaders.
- Stores restoration data in the current World's **`bakeinfo`** custom property.
- Packs completed bake images into the blend file.
- Keeps the sidebar tidy: the **Roblox Bake** tab appears in the **3D View's N-sidebar only while a Shader Editor is open in the same window**.

## Installation

Tested with **Blender 5.3.1**.

1. Download [RobloxBakeHelper.py](RobloxBakeHelper.py) using GitHub's **Download raw file** button.
2. Open **Edit → Preferences → Add-ons → Install from Disk** and select the `.py` file.
3. Enable **Roblox Bake Helper**.
4. Open a Shader Editor alongside your 3D View, or use a Shading workspace containing both editors.
5. In the **3D View**, press **N** and open **Roblox Bake**.

The add-on is a single Python file. No extra Python packages or Roblox Studio plugin are required to bake.

When updating, disable the old version, install the replacement and enable it again. Avoid installing both a package version and the single-file version simultaneously.

## Quick start

### Naming, batch baking and auto-save

Enter a base name in the **Bake Name** field, for example `Pistol`. Both **New Image** for a manual channel and **Bake Everything** use that field plus the channel suffix: `Pistol_Color`, `Pistol_Roughness`, `Pistol_Metal`, `Pistol_Normal`, `Pistol_Emission`. Object names are not used. Existing image names receive Blender's numeric suffix rather than being overwritten. Choosing an existing Target Image does not rename it.

**Bake Everything** creates a separate image for each of the five maps and bakes the current selection, restoring materials between channels. It stops on failure and keeps completed maps. It always restores between maps even when Restore After Bake is unchecked; that checkbox's previous value is restored afterward. This is one set of maps for the current selection/atlas, not separate exports for every selected object.

**Auto Save** is off by default. Enable it and choose **Output Folder** to export completed maps as PNG files. It applies to both the single Bake button and Bake Everything. Existing filenames receive numbered suffixes. Baked images stay packed as well. PNG export can clip emission values above 1; the packed floating-point emission image retains its original data. Save the blend file to preserve packed images.

### Bake an object onto itself

1. Select the mesh objects in Object Mode and leave **Selected to Active** off.
2. Choose a **Target Image**, or choose a channel and resolution and press **New Image**.
3. Press the matching **Prepare Color / Roughness / Metal / Normal / Emission** button.
4. Press **Bake**.

### Bake source objects onto a target

1. Select the source meshes, then select the target mesh last so it is active.
2. Enable **Selected to Active**. The active object is the target.
3. Give the target a UV map and materials on all faces being baked.
4. Choose or create a target image, prepare a channel, then press **Bake**.
5. Adjust **Cage Extrusion** and **Max Ray Distance** for your source geometry if the projection misses details.

Use a separate target image for each map. The target image must not also be connected as a texture in a source material. Multiple selected objects can bake into one atlas; their target UV layouts determine where the results land. Disable **Clear Image** when adding another batch to an existing image.

After baking, save the `.blend` to retain the packed image or export the image through Blender's Image Editor. Packing images does not itself remove their stored filesystem paths.

## The five maps

| Map | What is baked |
| --- | --- |
| **Color** | Unlit Base Color blended toward Emission Color by emission strength clamped to 0–1. Standalone Emission shaders contribute their color without HDR intensity. |
| **Roughness** | The shader's Roughness input, baked as data rather than shaded appearance. |
| **Metal** | The shader's Metallic input, including fully metallic surfaces that would otherwise produce black in a diffuse bake. |
| **Normal** | Native Cycles tangent-space normal baking with the original normal and bump connections retained. |
| **Emission** | Emission color multiplied by emission strength. |

Color and Emission targets use **sRGB**. Roughness, Metal and Normal targets use **Non-Color**. The chosen image's color space is set for the prepared channel and retained after restoration.

New Emission images use floating-point storage for values above 1. Existing 8-bit images can clip those values; export to an appropriate format or handle emission intensity separately in your runtime material.

For a standalone Emission shader, Metal is defined as **0** and Roughness as **1**. Normal baking does not replace the source shader graph. The normal channel swizzles remain as configured in Blender; the add-on does not automatically invert the green channel.

## Restoration and recovery

Preparation backs up the original Surface connections, active nodes, node selections, render engine and the bake settings that the add-on changes. It adds temporary nodes instead of rewriting the original shader inputs.

With **Restore After Bake** enabled, the add-on attempts restoration after its Bake operation finishes, including when baking fails. **Restore** can also be pressed manually.

The backup is JSON in **World → Custom Properties → `bakeinfo`**. Save the blend file while prepared if you want the backup to survive closing Blender. After reopening, enable the add-on and press Restore. Successful restoration marks the backup as restored; if required nodes or materials are missing, warnings are reported and the backup remains available.

Do not delete or rename original materials/nodes or switch Worlds while a bake is prepared. Keep the same object selection and active target between Prepare and Bake.

**Use this add-on's Bake button for automatic restoration.** Blender's separate native Bake button does not run the add-on's cleanup; press Restore manually afterward. The Bake button is synchronous, so Blender's interface may remain busy until the bake completes.

## Supported materials and limits

Supported Surface connections are a direct **Principled BSDF**, **Emission shader**, or color/value output. Reroutes on the Surface connection are supported. Texture and procedural networks feeding those supported shader inputs are evaluated normally.

**Mix Shader, Add Shader, shader groups and other unsupported Surface shaders are rejected before preparation**, rather than guessing which branch should supply a map. Normal baking keeps the existing shader graph.

The add-on does not modify geometry, generate UVs or cages, set Cycles device preferences, or configure Roblox materials. It requires mesh objects in Object Mode and a regular single-image target. For layered clothing, rigs or exported assets, the rest of your pipeline remains yours.

## AI disclosure

**The Python implementation was developed with substantial AI assistance through OpenAI's Codex/ChatGPT.** This was not limited to autocomplete: AI generated the initial implementation, wrote revisions and automated bake tests.

@Yarik_superpro defined the workflow and requirements, tested the add-on on real production assets, reported failures and directed fixes and interface changes. This README was also drafted with AI assistance and describes the implementation supplied here.

Automated tests were run in Blender 5.3.1 for the five maps, fully metallic materials, standalone Emission shaders, self-baking, Selected to Active, and restoration after saving/reopening a prepared file. These checks do not cover every possible material graph or production scene.

## Feedback and contributions

Bug reports and improvements are welcome. For a bake issue, include your Blender version, bake channel, whether Selected to Active is enabled, the active target object, and the error message. A small reproducible blend file helps; remove private content and stored paths before sharing it.

## License

[Apache License 2.0](LICENSE). Copyright 2026 Yarik_superpro.

This is an independent community tool and is not affiliated with or endorsed by Roblox or the Blender Foundation.

