# Survivor Arena

A one- to four-player cooperative FPS combat mod set in the Tatooine cantina, starport or medical center. Fight waves of Tusken raiders with a lightsaber and a blaster. Raiders enter through the front and back doors, with reinforcements following at intervals. In the fourth encounter, Pincer raid, riflemen and melee raiders arrive together through opposite entrances. The HUD counts down each reinforcement group. A red-bladed duelist leads the raiders. Watch the windup, guard as the blade arrives and attack during the opening. The Gamorrean gives you more time to read its heavy axe. Sidestep the overhead as it steps in, or jump the low sweep. Clear a wave to recover health and bring downed teammates back. If the party falls, any player can start a fresh run. The server owns movement, projectile and saber hits, enemy AI, wave progression and score.

The server runs compiled combat and movement routines from Jedi Outcast 1.04. The client renders locally owned SWG assets and can use saber motion from a local Jedi Outcast installation. The mod includes the selected JK2 gameplay functions, a survivor simulation, an independent SpacetimeDB adapter and a data-only client pack. [Source map and licenses](NOTICE.md)

## Characters and encounters

Open **Custom → Survivor Arena**, choose a venue and **Solo** or **Local Co-op**, then choose a Jedi (male or female), Stormtrooper, Ewok or Jawa. Saved Galaxies Reborn character drafts also appear here. To import a portable Character Creator Studio template, drop its JSON file on the character list then select the new entry and choose **Enter arena**. Each player assembles the body, clothing, hair and palette from their own SWG installation. Install any custom wearable skin through its launcher package. The realm shares the appearance recipe with the other admitted players. Characters use the same combat rules and can switch between saber and blaster with **X**.

Choose **Local Versus** at a venue for an elimination match on one PC. Choose **1v1**, **2v2**, **1v3**, **3-player FFA** or **4-player FFA**, then select a character and input in each window. The round starts when all players enter. In 2v2, P1 and P2 are Red and P3 and P4 are Blue. In 1v3, P1 faces the other three. Friendly fire is off. The last surviving player or team wins. The results screen offers a rematch, return to menu and exit. A disconnected fighter forfeits their place in the current round.

For local co-op, install the player profiles for the same realm. Choose **Local Co-op**, then the total number of players. The original window becomes the first player's setup and one companion window opens for each additional player. Each player chooses or creates a character and assigns an input device. The original window can use WASD and mouse. One player can use the alternate shared-keyboard layout and other players can choose distinct connected controllers. In the creator, choose **Soft**, **Cantina**, **Bright**, or **Studio** under **Avatar lighting** while inspecting skin, fur or clothing. Shared keyboard controls are **IJKL** to move, **U/O** to turn, **H/Y** to aim, **N** to attack, **M** to guard, **P** to jump, **B** to switch weapons and **G** to change view. A gamepad uses the two sticks, triggers, south and west face buttons, and right stick click.

When the whole party falls, all participating windows show the team's final score, wave and sector. Any seat can restart the shared run. **Return to menu** and **Exit game** apply to the window that selected them.

The third-person saber camera moves closer as fighters enter melee range and pulls back to show the room between encounters. The optional `camera/saber-chase-spacing.json` controls the transition. The close shoulder position comes from `camera/saber-chase-boom.json`. The spacing values set the near and far distances to the nearest living fighter and the extra rearward travel at full distance, all in metres.

The standalone pack owns its lobby copy, fighter descriptions, ordering, control guide, colors and fonts under `ui/`. Installing a venue copies this directory beside its manifest. The compatible client discovers the interface at runtime, uses it for fighter selection and the combat HUD. The roster keeps the selected fighter and deployment controls visible while scrolling through imported characters. The optional `ui/deployment.json` enables this layout. The pack includes Orbitron Bold for titles and Inter for controls and body text. Both fonts ship with their SIL Open Font License notices.

The pack enables `preload_roster` so the client prepares the preset character rigs while opening the level. Both seats can use the same prepared rig. Imported Studio designs are built from the selected appearance recipe.

Each sector has five encounters. **Door breach** starts with a duelist and Tusken raiders. **Crossfire** introduces a stormtrooper who commits to an aim before firing. Move off the firing line to dodge. Face the shot and tap saber guard just before impact to send the bolt back down its incoming path. A later impact on an already raised guard absorbs the bolt. **Imperial assault** pairs blaster fire with a Gamorrean wielding a heavy axe. Its swing hits harder and leaves a longer recovery. The HUD counts enemies still due through the doors. In **Pincer raid**, paired reinforcements approach from different doors. **Hunter ambush** sends Tusken sharpshooters alongside axe and staff fighters. The sharpshooter holds its aim, fires twice down the same line a quarter-second apart, then leaves an opening. Clearing the ambush advances the sector.

## Local Jedi Outcast saber animations

With a client that supports local motion tracks, run this on the machine that renders the game. Supply your own installed copies of the games.

```powershell
python prepare_motion.py "X:\Games\Star Wars Jedi Knight II - Jedi Outcast" "<Bevy client root>"
```

Restart the arena client after preparing the tracks. Seven fast-style attacks, two lateral transitions, four diagonal preparations, an overhead preparation, three directional knockaways and blade-clash rebounds use the humanoid GLA frames from the retail PK3 archives. The two lateral attacks include every retail guard-to-strike frame, including the final wrist turn before the first strike frame. A connected return enters the strike directly from the current pose. When you release attack, the directional return starts from the last frame of your cut. The two widest diagonal joins use an extra animation interval for the wrist to turn into recovery. The pack sets the third-person tip speed for these recovery clips. A fresh attack, guard or jump can interrupt that recovery. A timed block plays the knockaway for the side of contact and can flow straight into a riposte. Rerun the converter to update a previously prepared motion file. For first-person lateral cuts, `lateral_view_center_depth` sets the forward fraction of blade length as it crosses the center of the view. The side guards retain the authored width. The two values in `lateral_view_phase_lead_ms` advance the middle of the opening swing and let the linked wrist spend longer turning back. Both offsets taper to zero at the ends so the next cut starts on its published beat. The client fits shoulder-to-elbow and elbow-to-wrist directions to the SWG skeleton. The first-person view uses wrist travel and the retail saber emitter direction transformed through Kyle’s right-hand attachment, with a forward-facing swipe for camera clearance. The server continues to determine hits and combo windows.

When guard is buffered during a cut, the arm lifts through two adjacent frames of the retail overhead knockaway. Its last lift frame is also the first frame of the parry, so both hands keep their grip through impact. A guard raised from rest uses the retail standing block. With at least eight energy, pressing guard during a cut cues the local arm lift at 72 percent of the outgoing animation. A server-confirmed block triggers the contact spark and recoil.

The converter writes one player-local file under `.local/action-motion/`. Removing that file restores SWG-only animation. Keep the converted tracks out of source control and release bundles.

Set `scorch_heat_spread` and `scorch_soot_transparency` between 0 and 1 to tune the glowing edge and the amount of surface texture visible through cooled soot. Both saber scrapes and blaster impacts use these settings. Map an exact retail shader path to `wood`, `metal` or `other` in `contact_materials` to select the burn, spark and impact sound for that surface. The cantina floor grates and doors use metal. The bookcase uses wood.

The pack lists attack clips in `sounds_during_hit`. If damage arrives with a new swing or shot, the impact plays immediately and the attack keeps its own sound timing. A downed fighter drops any pending swing sound.

A raised saber can intercept a sweeping gaderffii one simulation tick before it reaches the defender. The staff prop names its recoil animation in `block_recoil_clip` so the client can place parry sparks along the saber near the displayed staff surface.

## Play on Windows

Use a Bevy client with action-pack schema 2, support for at least 65 animation clips per pack, and indoor_arena, chase camera, layered_locomotion, walk_upper, particle_contact_trails, sounds, sounds_during_hit, sample_start_ms, view_swings and view_guard.recovery support, a player-owned pre-CU SWG content pack, Python 3.10+, PowerShell 7, CMake with a C compiler, Rustup and SpacetimeDB standalone 2.10.0. From this repository run:

```powershell
./Start-Arena.ps1 -Standalone '<path to spacetimedb-standalone.exe>' -ClientRoot '<game client root>'
```

The launcher builds the GPL combat library and the separate realm WASM, starts a dedicated loopback host on port 38431, provisions four player identities on first use, installs the selected pack and profiles, and runs the simulation. Start the compatible client and choose **Custom → Survivor Arena → Arena → Cantina Holdout**, then choose the party size under **Local Co-op** or choose **Solo**. Escape leaves the arena. The host persists the match in `.local/arena`. Reuse the same state directory and port to resume. Ctrl+C ends the hosting session.

Choose **Campaign** and a faction. Select one of six faction fighters, create a fighter or use a saved character. **Continue to map** opens the selected faction's story.

| Faction | Campaign | Assignment |
|---|---|---|
| Jedi | The Quiet Manifest | Trace a forged passenger seal before it exposes eleven families. |
| Sith | The Empty Chair | Challenge Marrek's succession rite and discover what happened to the previous challengers. |
| Rebel | Nine Seconds of Daylight | Recover an approach beacon and guide a rescue ship through a nine-second landing window. |
| Imperial | Orders Under Seal | Expose a forged evacuation order before the garrison abandons the port. |

Select an unlocked seal and choose **Begin duel**. Each faction faces twelve named opponents. A win unlocks the next seal for that faction and realm identity. Staff and axe fighters brace through the approach and leave an opening after impact. Saber duelists can turn frontal cuts and bolts back on you. Gunners give ground as they reload, and veteran sharpshooters commit their second shot to the first shot’s lane. A flank, timed parry or attack during recovery gives you a clean hit. Cleared seals can be replayed. The cantina host runs the solo duels using all three venues' local navigation files. Headless hosts can pass repeated `--campaign-navigation LEVEL PATH` arguments to `server.py serve` for the infirmary and starport.

For two computers, use `-Seats 1` on the host. Give player 2 only their own `player-2.json` file privately. On their machine, run `python install.py "<client root>" "<path to player-2.json>"` and forward local port 38431 to the host's loopback port over an authenticated tunnel. Each machine prepares its own SWG content. The operator and worker profiles and host signing key stay on the server. The host reads its own walkable floors, shell wall faces and passable doorways from `.local/navigation.json`. The launcher generates this file from the host’s SWG installation using the client checkout on first run. For a headless host, supply the generated file with `-Navigation`. Keep this retail-derived file local.

| Control | Action |
| --- | --- |
| WASD, mouse | Run and aim |
| V | Switch between the initial chase view and first person |
| Left mouse | Swing a saber or fire the blaster. Hold attack and change movement direction to steer follow-up cuts. Neutral follow-ups reverse across the body. |
| A or D, then left mouse | The opening cut remembers the strafe direction for 100 ms after release. Hold attack and reverse strafe as the blade crosses the target to chain return cuts. The input buffer opens 35% into each cut. A brief gap between strafe keys preserves the moving swing for up to 100 ms while the fighter is still moving sideways. Repeating the same side brings the weapon back around in a preparation pose. Reverse strafe during its first 100 ms to redirect the next cut. |
| Right mouse with saber | Guard against a frontal attack. Blocking in the first 200 ms breaks the attacker’s swing. Click attack immediately for a riposte, holding W to lunge forward. |
| Right mouse with blaster | Hold to charge the pistol and release to fire. Charge builds in 200 ms steps and peaks at one second. |
| X, Space | Switch weapon, jump |
| R | Restart after party defeat |

## Starport Siege

Pass `-Level starport` to Start-Arena.ps1 with the same standalone and client-root arguments. This installs **Starport Siege** under **Custom → Survivor Arena**. Its realm uses port 38432 by default and keeps its own seats and progress. Players start in the Tatooine starport concourse. Waves enter from the three exterior doors. When installing a transferred player profile on another machine, pass `--level starport` to install.py. The host extracts walkable surfaces from its local SWG content pack.

## Infirmary Lockdown

Pass `-Level infirmary` to Start-Arena.ps1 to install the medical center and its two seats. The realm defaults to port 38433. Players start in the central ward, with enemies approaching from entrances at opposite ends. Use `--level infirmary` when installing a transferred seat.

## Standalone client package

Run `python package_client.py Survivor-Arena.zip` to build the client presentation for all three venues. Extract the archive at the Galaxies Reborn client root. On a compatible client, open **Custom → Survivor Arena**, choose a venue and seat, then inspect a fighter and choose **Enter arena**. A host supplies each player’s private seat separately. The archive includes the venue themes, licensed launcher fonts, control guide and fighter cards. Edit `ui/fighter-cards.json` to change the accent and suggested input sequence for a fighter. Set tile height, corner radius, insignia size and selection colors in `ui/roster-style.json`. The infirmary and starport each override the roster colors in their own `ui/<venue>-roster.json`. Both the installer and ZIP builder resolve these overrides into the same standalone roster style. The default card covers Character Creator Studio imports. The optional `ui/dossier.json` styles the selected fighter header with the venue panorama, fighter accent and insignia. Set the header height, emblem size, backdrop color and imported-character role there. Older clients can ignore this optional file. The optional `ui/lobby.json` enables venue artwork on destination cards and supplies the labels for the expandable control guide. Packs without this file show the full guide inline. The simulation runs on the host. Retail content is resolved from the player's installed content pack.

## Build and verify independently

The public repository builds without the client or any retail files. The worker and the WASM communicate through an authenticated server interface. The default wave contains three raiders. Each cleared wave adds pressure up to twelve simultaneous enemies. Players share a score and deal no friendly fire.

```powershell
cmake -S engine -B build
cmake --build build --config Release
cargo build --release --locked --target wasm32-unknown-unknown --manifest-path realm/Cargo.toml --target-dir target
python verify.py --kernel build/Release/jk2_arena.dll
```

For the live regression, start a dedicated standalone host with `./Start-Realm.ps1 -Standalone '<path>'`. Then run:

```powershell
python verify.py --kernel build/Release/jk2_arena.dll --wasm target/wasm32-unknown-unknown/release/survivor_realm.wasm
```

The verifier provisions a fresh database and exercises two players, an outsider, worker restart, wave completion, team defeat, restart and lease expiry. For manual operations use `python server.py provision --help` and `python server.py serve --help`. Linux builds use the shared library produced by CMake in place of the Windows DLL.

## Integration

The client pack requests up to 14 cm of collision-limited movement preview while the next realm frame is in flight. The worker resolves player positions, contacts and damage. Directional saber attacks use the movement keys held when the attack was pressed, including buffered follow-up cuts. First-person swings advance on rendered frames between realm updates.

Weapon swings, impacts, clashes and blaster shots use WAV samples in the local SWG content pack. The standalone Windows client uses the same ABI 10 swg_juce_audio.dll that ships beside the standard client executable.

The client discovers `mods/swg-jk2-survivor-arena/action-pack.json`. Schema 2 adds first-person aim, per-style SWG appearances, multiple visible actors, short beam traces and an authoritative status line. Each view_swings entry names a clip and specifies windup and follow-through orientations in degrees (yaw, pitch, roll). The client interpolates these poses for the first-person weapon. For the clips listed in view_guard, grip_offset_m moves the hand in view space and forward_fraction sets the fraction of blade length extending away from the eye. The optional incoming_swings list lets a raised first-person guard turn toward a nearby actor winding up a listed attack and facing the defender. Optional side_grip_travel_m vectors add hand travel in metres for negative and positive incoming yaw, scaled by the sine of the angle from straight ahead. This lets a right-handed character lift the hilt when blocking across the body. The realm still checks guard input, facing and contact. For a clip also listed in contact_clips, the optional view_guard.recovery supplies the grip offset and forward fraction reached during the knockaway. A private seat profile supplies the endpoint and credential. `enter` opens an epoch, `input` accepts sequenced controls and `leave` closes it. The caller-specific `action_scene` supplies poses and presentation. During a jump, the optional lower_clip, lower_serial, lower_elapsed_ms and lower_duration_ms fields carry the leg animation through takeoff and landing, including while a saber cut owns the upper body. Only the worker reads pending input and the recoverable checkpoint or submits a simulation frame. SpacetimeDB atomically fences stale commits, acknowledges consumed input and expires inactive seats independently of the worker.

To uninstall, close the mode and remove its installed presentation and seat profiles. If the mod is installed as a Git submodule, deinitialize that submodule. Host state can be retained for a later session. The private client, its Git history and game assets are outside this repository.

The fighter detail header uses original vector insignia from `ui/insignia.ttf`. Map a fighter ID to a private-use glyph in `ui/insignia.json`, with `default` for imported characters. The two files travel together in each venue package.

Each venue installs its launcher artwork as `ui/lobby-banner.jpg`. The venue picker and fighter roster share that image. On compatible clients, ui/masthead.json sets the wide and compact banner heights in pixels and the RGB shade behind the title. Each venue supplies its own photograph or illustration. A compatible client accepts a JPEG up to 2048 by 1024 pixels and 1 MiB. Omitting the file keeps the text header. Run `python package_client.py Survivor-Arena.zip` and extract the resulting `mods/` directory into the client installation. Private seat profiles and player-built retail content are installed separately.

The optional `lateral_view_grip_m` array in `action-pack.json` controls the first-person hand on the authored cuts listed in `return_pairs` and their preparations. Its three values are lateral travel, vertical offset and depth offset, in metres. Lateral travel follows the signed blade direction on screen. The depth offset is strongest at the side guard and fades to zero as the cut crosses center. Omitting the array keeps the original hand path.

The two Jedi presets and the Jawa specify a first-person cuff fit in `view_sleeve_fit`. The client pulls the sleeve back by `setback_m` metres and tapers its radius by `radius_scale` from elbow to wrist when building the saber and blaster arms. An open wrist rim can extend beneath the fitted cuff while the fingers keep their native grip. The pack contains the fit values. The player supplies the SWG geometry locally.

### Character select portraits

Character selection, the campaign map marker and dialogue render the fighter from the same local SWG body recipe used in combat. The venue interface selects a looping idle for the portrait. Imported fighters keep their selected clothing and appearance.

Campaign opponents carry chapter-specific weapons. A bowcaster covers three lanes at once, the E-11 leads a moving target with a fast pair, and the T-21 holds one lane for a three-shot burst. A military pike can catch a retreating fighter, a shock lance leaves a longer stagger, and a vibro-ax can break an early guard. Strike from the flank or time a riposte when a boss starts bracing against repeated frontal hits.

Cantina hosts running Start-Arena with a compatible client checkout generate table footprints and separate supports for chair seats and backrests from the host's retail installation. Both seats deploy on the open main floor. Grounded fighters stop at furniture and can jump onto its supporting surfaces. The host traces sabers and blaster bolts against the installed chair and table meshes. A square saber hit recoils, and a glancing cut scrapes along the surface. Clients place sparks and cooling marks on their own geometry. An older explicit navigation file supplied without a client checkout still supports floor-and-door play.

The optional `action_strike_scene` realm view includes the velocity of the point on the blade that struck the defender, in arena metres per second, and the elapsed simulation time since contact, in milliseconds. This lets a client show the direction and age of a confirmed hit even after the attacker starts another move. The event expires with the wound's contact streaks. Older clients can continue using `action_impact_scene`.

The optional `motion/lateral-view-arc.json` controls how the first-person hand presents a lateral cut and its preparation. `incline_deg` tilts the plane used to read the authored blade bearing. `center_depth` sets the fraction of blade length extending forward at screen center. The client joins the side guards with an elliptical arc so the tip rises smoothly to center and descends toward the other guard. The companion `motion/lateral-grip-setback-m.json` sets how far the wrist sits back throughout the first-person lateral preparation and cut, in metres.

The optional `motion/return-acceleration.json` sets initial first-person angular acceleration in radians per second squared for named linked lateral cuts. The renderer eases back to its full turn rate over 110 ms at the reference guard angle. A wider guard extends that interval in proportion to the blade tip's turning radius. The worker owns hit timing.

`motion/switch-lift.json` controls hand placement while switching into first person during a lateral cut. A weight of zero retains the forward reach of the grip. A weight of one uses the available vertical space to lift the hilt into frame. Each entry names a cut from `return_pairs`. Omitted cuts use one.

The optional `motion/return-grip-m.json` maps a linked cut to a grip offset in metres in the first-person weapon pivot. Its components follow the pivot X, Y and Z axes. The offset peaks midway through the action and fades at both ends. Each vector is limited to 0.30 m.

`motion/return-phase-ms.json` lets each cut in `return_pairs` override the shared phase offset when one lateral strike links directly into another. Values are milliseconds between -80 and 80. A negative value holds the wrist longer near the outgoing guard before it crosses center. The adjustment tapers to zero at both ends of the clip. Preparations and omitted cuts use the shared timing.

`motion/return-native-pose.json` sets how closely a linked first-person cut follows the equipped SWG saber's attachment on the character. Weights range from zero to one. The default backhand uses 0.6 and the default forehand uses 0.8. The client samples the socket from the locally retargeted character animation to carry the wrist through the reversal while keeping the tip forward. The optional `motion/character-return-native-pose.json` overrides individual cuts by character preset. The Ewok and Jawa use a weight of 0.65 on the forehand return. Both Jedi presets use the first-person cut track for the backhand return, with zero additional rotation or grip adjustment from the third-person socket. The optional `motion/character-return-framing.json` weights the shortest grip movement that keeps the tip and pommel inside the first-person view. Each preset can select this independently for either return cut.

The optional `motion/character-opening-native-pose.json` sets the attachment weight for lateral first-person cuts started from locomotion or rest. The Jawa forehand follows the locally retargeted wrist at full weight through its opening sweep.

Packaging also writes `motion/character-return-bearing.json`. For the two Jedi presets it samples nine horizontal blade directions from the simulation's 400 ms strafe backhand. The first-person client blends toward those directions with a visual lead that grows from 55 to 95 ms through the sweep, then releases the wrist into recovery. The optional `motion/character-return-bearing-accel.json` limits the displayed wrist acceleration in radians per second squared while the guide is active. The opposite return follows the character socket and a pack-defined strike elevation. The realm still resolves each hit.

The optional `motion/character-return-elevation-deg.json` steers the first-person blade through a specified elevation at mid-cut. Negative values lower the tip relative to the aim line. Both Jedi presets use a -6 degree backhand target to bring the animated tip through the level of the hit sweep. The correction eases out toward the finish.

The optional `motion/character-return-reach-m.json` sets a horizontal wrist reach in metres for a linked first-person cut. Both Jedi presets draw the backhand grip inward toward a 0.56 m radius through mid-cut, then release it toward the next swing.

`motion/cut-recovery-blend-ms.json` sets the minimum first-person blend time for a recovery clip immediately following a cut. Both lateral recoveries use 280 ms, bounded by the remaining clip time. The wrist and hilt ease toward the recorded guard pose over that interval. A new attack can interrupt the blend.

The optional `motion/character-return-phase-ms.json` overrides the linked-cut timing offset for an individual character and cut. Both Jedi presets use a 48 ms backhand lead through the middle of the cut. The timing adjustment eases to zero at both ends. The optional `motion/character-moving-return-phase-ms.json` sets a separate timing offset when a moving fighter chains one lateral cut directly into another. On the two Jedi rigs it delays the middle of the first-person forehand by up to 28 ms so the blade reaches the target closer to the observed contact.

The optional motion/preparation-turn-rad-s.json file sets the preferred peak first-person turn speed for a named lateral preparation, in radians per second. A wider redirect gets more time to turn the wrist, up to 200 ms. The next authorized strike can take over immediately.

The optional `fx/beam-light-range-m.json` sets the range in metres for each blade light. The arena uses a 1.0 m range and a 1.5 intensity scale to light nearby fighters and the floor while preserving robe colors farther from the blade. The optional `fx/beam-core-light-fraction.json` blends white core light into the colored spill in linear RGB. The arena uses 0.08. Omitting the file gives the spill the blade tint alone.

The optional `fx/saber-hit-light-ms.json` sets the duration of the light on a fighter struck by a saber. The arena uses 125 ms so the struck clothing still catches light when a hit arrives during the next guard. The flash starts at the age of the displayed blade contact, so a late hit reaches the screen with the light already cooling. Packs can specify 1–1000 ms. The client default is 180 ms.
