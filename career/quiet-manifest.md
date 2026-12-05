# The Quiet Manifest

Jedi career design for the survivor arena mod. One fighter, one opponent, one contested piece of ground. A clean opening can end a duel in any chapter. Later opponents get harder by concealing intent, controlling distance and recovering intelligently. Health inflation would undermine those lessons.

## The wager

A relief freighter on Tatooine has eleven passengers and twelve transit seals. Someone is using the spare seal to identify the children of people who survived the purge. The Jedi trained the courier who stamped the first eleven. Exposing the forgery in public would expose those families. The player has until departure to trace the twelfth seal upstream and cut the connection.

The final opponents belong to a clandestine Sith sect on the frontier. Its master teaches a single initiate and sells intelligence through Imperial intermediaries. Both are original characters. The story can resolve locally within the Galaxies era.

## The twelve duels

The native Bevy lobby displays an illustrated port district and twelve interior floor plans. Choose **Campaign**, select a faction and fighter, then choose **Continue to map**. Select a numbered seal to inspect the opponent, approach and dueling ground. The portrait follows the route to the selected briefing. Browsing the atlas does not award a victory.

Install the campaign into a local cantina pack using `python install_atlas.py ART_DIRECTORY PACK_DIRECTORY` from this directory, or pass `--campaign-art ART_DIRECTORY` to the mod installer. The two original local art plates are `port.webp` and `rooms.webp`. The latter contains four columns and three rows in chapter order.

Each exchange below plays before control passes to the fighter. “You” uses the selected or created avatar. Each victory changes what the Jedi knows or can do next.

Each faction offers six fighters. The two hooded Jedi use their local SWG appearances. The other fighters wear combinations of character-creator garments with faction colors. A Character Creator Studio import keeps the player's own design through character select, briefing and combat.

The duel uses the SWG mobile template listed for its chapter in `career/opponents.json`. For example, Nemi wears a Mon Calamari medic outfit, Lio wears scout trooper armor, and Brak uses a Trandoshan pirate captain model. The client resolves these outfits from the player's local SWG content pack. All three venues use the same cast list. Briefings render the speaker's local body and outfit, including the chosen player design on reply lines. The roster and map token use the same camera framing.

| Fight and location | Opening exchange | Threat, tell and answer | Consequence |
|---|---|---|---|
| 1. Nemi Pell, cantina back room | **Nemi** “Count the seals before you tell me I did well.” **You** “Twelve. Who was the last passenger?” **Nemi** “Take the stamp from me. Quietly.” | A friendly practice-staff bout to first disarm. She plants her front heel before one committed overhead. Step off line and touch her exposed glove. | Nemi hands over the spare stamp. Its handle smells of infirmary solvent. |
| 2. Daro Sinn, infirmary receiving bay | **Daro** “That solvent took the serial off. How'd you find me?” **You** “You kept the rag.” | A vibroknife rush followed by a short return slash. One retreat invites the follow-up. Let it pass before closing. | The rag conceals a freight claim for a case of blank seals. |
| 3. Vessa Taal, starport baggage lane | **Vessa** “The case is insured. My hands aren't.” **You** “Holster it and you keep both.” | A blaster pistol dictates range. Its sight rises for a single deliberate shot. Time a deflection and advance during the holster-side recovery. | Vessa yields her claim reader. Someone has already claimed the case twice. |
| 4. Orun Bek, cantina kitchen | **Orun** “The first buyer paid me. The second knew my daughter's name.” **You** “Then we both need the receipt.” | A hooked polearm catches a straight retreat. Read the change of lead hand, slip inside the hook and take the shaft with the guard. | The receipt identifies the clinic terminal that printed both claims. |
| 5. Iri Venn, infirmary records room | **Iri** “A Jedi took my brother through that door. He never wrote.” **You** “Show me where they sent him.” | Paired short blades alternate high and low. A crossed guard signals a delayed third cut. Hold distance through the pause and counter her recovery. | Iri opens the terminal. Her brother was the first person traced using a spare seal. |
| 6. Lio Kest, starport loading bridge | **Lio** “When the ship clears the tower, that record clears with it.” **You** “Then take your finger off the switch.” | A carbine burst pins the approach while Lio circles toward the switch. Cross between bursts and use Force push to separate him from the controls. | The Jedi delays departure and isolates the outbound signal. |
| 7. Sava Rinn, cantina service passage | **Sava** “You heard the shot before I drew.” **You** “I heard your other hand.” | A pistol feint hides a shock baton. The baton hand closes before the muzzle rises. Deflecting too early concedes the inside lane. Pivot and punish the baton swing. | Sava gives up a receiver keyed to a bounty hunter in the clinic. |
| 8. Brak Olan, infirmary isolation ward | **Brak** “One door behind you. One in front. Pick.” **You** “You forgot the bed rail.” | A wrist launcher denies floor space while a scattergun covers the gap. A wrist lamp precedes the arming pulse. Force leap over the marked strip during the reload. | Brak's contract names the families and the officer paying by confirmed identity. |
| 9. Captain Eda Voshen, starport customs hall | **Eda** “Those names bought eleven exit visas.” **You** “You sold the return addresses.” | A cortosis-weave dueling blade lets her bind a saber. She turns her wrist inward before the bind and follows with a sidearm shot. Break contact sideways and counter the draw. | Eda surrenders the transmission key. The list is being copied under the cantina. |
| 10. Tovan Rusk, cantina cellar | **Tovan** “I taught your courier to sign. I could have taught her to live.” **You** “She trusted you with their names.” | A fallen guardian uses a single saber, familiar counters and a Force pull against habitual retreats. His free palm opens before the pull. Step across the line and change the timing of the return cut. | Tovan breaks his oath to the sect and reveals the apprentice's relay. |
| 11. Sith initiate Senra Vaul, starport relay room | **Senra** “My master asked for one name. I brought him eleven.” **You** “Did he ever ask for yours?” | A saberstaff controls both exits. Senra feints the trailing blade, then pushes when the Jedi braces for a cut. Watch her rear hand release and re-enter along the vacated flank. | Senra yields the relay. Her master carries the only remaining paper copy aboard the freighter. |
| 12. Sith Master Oth Marrek, freighter boarding lock | **Marrek** “Cut me down. Someone will pay a fortune to know why.” **You** “Open your hand. This ends without a witness list.” | A precise single saber, delayed riposte, Force pull and short lightning channel. His response follows the player's last committed approach. Draw the riposte, angle away from the pull and close when his saber lowers to channel. A decisive disarm ends the duel. | Marrek loses the manifest. The Jedi destroys it and lets the evacuees choose their own destinations. Nemi stamps the departure slip for eleven passengers, then breaks the stamp. |

## Portraits, pacing and persistence

Use a bust of the actual opponent and a bust of the player's current appearance, including creator imports. Present the two speakers on opposite sides with names and manually advanced subtitles. The speaker inhales, lifts their head slightly and settles as their line ends. The listener holds a quiet idle. Reduced motion uses a still portrait and a lit speaker border. Continue and skip both lead to the same duel start. The introduction never consumes combat time.

SpacetimeDB tracks completed chapters and first-clear XP separately for each identity and faction. A victory opens the next chapter in that faction. A replay keeps the existing frontier and XP. On upgrade, the original shared checkpoint stays with the Jedi campaign because older saves contain no faction history. Existing trained skills carry forward. Future purchases draw from XP earned in their discipline.

The three other casts live in `career/faction-opponents.json`. The Sith succession trial ends against Darth Veyr, the Rebel evacuation against Admiral Meris Kade, and the Imperial inquiry against Colonel Torvin Hale. They use the same three local venues. Each faction chapter in `career/atlas.json` supplies its opponent, tactics, briefing and dialogue.

## Fighter selection

Offer **Choose a fighter** and **Create or import** for each theme. The presets below are original character concepts for the creator. Each theme has three male and three female fighters. A custom character retains the selected theme's campaign eligibility. Jedi is the first authored campaign.

| Theme | Male presets | Female presets |
|---|---|---|
| Jedi | Tal Oris, silver-haired field medic with a wrapped grip · Bren Avo, shaven-headed temple guard with a long hilt · Olan Tev, freckled courier in sand robes | Nia Tor, gray-braided archive keeper · Ressa Olin, cropped-haired pilot in a short robe · Vale Senn, dark-haired healer with a green sash |
| Sith | Kal Varo, white-haired relic broker · Dorren Mal, scarred dueling tutor · Sev Ordan, black-clad court attendant | Aris Keth, copper-haired tomb surveyor · Tessa Vorn, masked acolyte in ash gray · Mora Vel, silver-braided exile |
| Rebel | Ren Salo, grease-stained flight mechanic · Davin Pell, mustached field surgeon · Arno Kesh, weathered scout in a dust cloak | Jessa Moll, red-scarved blockade runner · Cala Brek, short-haired signals officer · Vel Issen, veteran rifle instructor in a faded coat |
| Imperial commando | Bram Tal, heavy breacher with a shaved head · Kel Rinn, camouflaged tracker · Haro Des, gray-haired demolitions specialist | Torra Ven, close-cropped squad leader · Ina Marr, braided rescue specialist · Kes Daro, armored scout with a painted shoulder plate |
