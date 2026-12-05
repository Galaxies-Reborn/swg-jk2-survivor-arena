//! SPDX-License-Identifier: MIT
//! Session ownership, private checkpoints and atomic publication for the arena server.
mod character;
use serde::{Deserialize, Serialize};
use serde_json::json;
use spacetimedb::{Identity, ReducerContext, SpacetimeType, Table, ViewContext};

#[derive(SpacetimeType, Clone, Serialize)]
pub struct Input {
    seq: u64,
    forward: i8,
    side: i8,
    turn: i8,
    look: i16,
    pitch: i16,
    button: String,
}

#[spacetimedb::table(accessor=seat,private)]
pub struct Seat {
    #[primary_key]
    slot: u8,
    #[unique]
    owner: Identity,
    epoch: u64,
    seq: u64,
    online: bool,
    seen: i64,
    inputs: Vec<Input>,
}
#[derive(SpacetimeType, Clone, Deserialize)]
pub struct Actor {
    slot: u8,
    x: f32,
    y: f32,
    z: f32,
    yaw: f32,
    health: u8,
    energy: u8,
    style: u8,
    clip: String,
    serial: u64,
    elapsed_ms: u32,
    duration_ms: u32,
    pitch: f32,
}
#[spacetimedb::table(accessor=costume,private)]
pub struct Costume {
    #[primary_key]
    slot: u8,
    selection: String,
}

/// Cosmetic selections belong to the admitted identity and survive a reconnect.
#[spacetimedb::reducer]
pub fn select_character(ctx: &ReducerContext, selection: String) -> Result<(), String> {
    let seat = ctx.db.seat().owner().find(ctx.sender()).ok_or("unassigned identity")?;
    if seat.online { return Err("Leave the arena before changing character".into()); }
    character::validate(&selection)?;
    let slot = seat.slot;
    let selected = Costume {slot, selection};
    if ctx.db.costume().slot().find(slot).is_some() { ctx.db.costume().slot().update(selected); }
    else { ctx.db.costume().insert(selected); }
    Ok(())
}

#[spacetimedb::table(accessor=arena,private)]
pub struct Arena {
    #[primary_key]
    id: u8,
    owner: Identity,
    worker: Option<Identity>,
    revision: u64,
    last_step: i64,
    state: String,
    actors: Vec<Actor>,
    caption: String,
    trails: Vec<Vec<f32>>,
}
#[spacetimedb::reducer(init)]
pub fn init(ctx: &ReducerContext) {
    ctx.db.arena().insert(Arena {
        id: 0,
        owner: ctx.sender(),
        worker: None,
        revision: 0,
        last_step: 0,
        state: "{}".into(),
        actors: vec![],
        caption: "Waiting for simulation".into(),
        trails: vec![],
    });
}
#[spacetimedb::reducer]
pub fn admit(
    ctx: &ReducerContext,
    first: Identity,
    second: Identity,
    worker: Identity,
) -> Result<(), String> {
    let mut a = ctx.db.arena().id().find(0).ok_or("missing realm")?;
    if ctx.sender() != a.owner
        || a.worker.is_some()
        || [first, second, worker].contains(&a.owner)
        || first == second
        || worker == first
        || worker == second
    {
        return Err("invalid roster or operator".into());
    }
    for (slot, owner) in [(1, first), (2, second)] {
        ctx.db.seat().try_insert(Seat {
            slot,
            owner,
            epoch: 0,
            seq: 0,
            online: false,
            seen: 0,
            inputs: vec![],
        })?;
    }
    a.worker = Some(worker);
    ctx.db.arena().id().update(a);
    Ok(())
}
// Upper slots leave existing enemies and persisted encounters at their original IDs.
const PLAYER_SLOTS: [u8; 4] = [1, 2, 31, 32];

#[spacetimedb::reducer]
pub fn admit_companions(ctx: &ReducerContext, third: Identity, fourth: Identity) -> Result<(), String> {
    let a = ctx.db.arena().id().find(0).ok_or("missing realm")?;
    if ctx.sender() != a.owner || a.worker.is_none() || third == fourth {
        return Err("invalid companion roster".into());
    }
    for (slot, owner) in [(31, third), (32, fourth)] {
        if owner == a.owner || Some(owner) == a.worker || ctx.db.seat().owner().find(owner).is_some() {
            return Err("duplicate companion identity".into());
        }
        ctx.db.seat().try_insert(Seat { slot, owner, epoch: 0, seq: 0, online: false, seen: 0, inputs: vec![] })?;
    }
    Ok(())
}
fn lease(ctx: &ReducerContext, epoch: u64) -> Result<Seat, String> {
    let p = ctx
        .db
        .seat()
        .owner()
        .find(ctx.sender())
        .ok_or("unassigned identity")?;
    if !p.online
        || p.epoch != epoch
        || ctx.timestamp.to_micros_since_unix_epoch() - p.seen >= 5_000_000
    {
        return Err("session expired".into());
    }
    Ok(p)
}
#[spacetimedb::table(accessor=lease_clock,private,scheduled(check_leases))]
pub struct LeaseClock {
    #[primary_key]
    #[auto_inc]
    id: u64,
    scheduled_at: spacetimedb::ScheduleAt,
}
fn expire_sessions(ctx: &ReducerContext, now: i64) -> bool {
    let mut changed = false;
    for mut s in ctx.db.seat().iter().collect::<Vec<_>>() {
        if s.online && now - s.seen >= 5_000_000 {
            s.online = false;
            s.inputs.clear();
            ctx.db.seat().slot().update(s);
            changed = true;
        }
    }
    if changed {
        presence_changed(ctx);
    }
    changed
}
#[spacetimedb::reducer]
pub fn check_leases(ctx: &ReducerContext, clock: LeaseClock) -> Result<(), String> {
    if ctx.sender() != ctx.database_identity() {
        return Err("realm clock required".into());
    }
    expire_sessions(ctx, ctx.timestamp.to_micros_since_unix_epoch());
    if !ctx.db.seat().iter().any(|p| p.online) {
        ctx.db.lease_clock().id().delete(clock.id);
    }
    Ok(())
}
fn presence_changed(ctx: &ReducerContext) {
    let mut a = ctx.db.arena().id().find(0).unwrap();
    a.revision += 1;
    ctx.db.arena().id().update(a);
}
#[spacetimedb::table(accessor=venue,private)]
pub struct Venue {
    #[primary_key]
    id: u8,
    pack: String,
}

#[spacetimedb::reducer]
pub fn set_venue(ctx: &ReducerContext, pack: String) -> Result<(), String> {
    let arena = ctx.db.arena().id().find(0).ok_or("missing realm")?;
    if ctx.sender() != arena.owner || arena.worker.is_some() || !matches!(pack.as_str(), "jk2-survivor-starport" | "jk2-survivor-infirmary") {
        return Err("Select an available venue before admitting the party".into());
    }
    ctx.db.venue().try_insert(Venue { id: 0, pack })?;
    Ok(())
}

#[spacetimedb::reducer]
pub fn enter(ctx: &ReducerContext, pack: String) -> Result<(), String> {
    enter_session(ctx, pack, None, None)
}

#[spacetimedb::reducer]
pub fn enter_versus(ctx: &ReducerContext, pack: String, format: String) -> Result<(), String> {
    let capacity = match format.as_str() {
        "1v1" => 2,
        "ffa3" => 3,
        "2v2" | "1v3" | "ffa4" => 4,
        _ => return Err("Unknown versus format".into()),
    };
    let seat = ctx.db.seat().owner().find(ctx.sender()).ok_or("unassigned identity")?;
    if !PLAYER_SLOTS[..capacity].contains(&seat.slot) {
        return Err("Seat outside this match roster".into());
    }
    enter_session(ctx, pack, Some(&format), None)
}

#[spacetimedb::table(accessor=career,private)]
pub struct Career {
    #[primary_key]
    owner: Identity,
    completed: u8,
}

// Existing shared saves have no record of which storyline earned each win.
// The original Jedi campaign retains that frontier; other campaigns start at chapter one.
#[spacetimedb::table(accessor=faction_wins,private)]
pub struct FactionWins {
    #[primary_key]
    owner: Identity,
    sith: u8,
    rebel: u8,
    imperial: u8,
}

fn frontiers(jedi: Option<Career>, other: Option<FactionWins>) -> [u8; 4] {
    let first = jedi.map_or(0, |row| row.completed);
    other.map_or([first,0,0,0], |row| [first,row.sith,row.rebel,row.imperial])
}

fn record_clear(ctx: &ReducerContext, owner: Identity, role: &str, chapter: u8) -> Result<(), String> {
    let index = discipline(role)?;
    if index == 0 {
        match ctx.db.career().owner().find(owner) {
            Some(mut row) if row.completed + 1 == chapter => { row.completed = chapter; ctx.db.career().owner().update(row); }
            None if chapter == 1 => { ctx.db.career().insert(Career {owner, completed:1}); }
            _ => {}
        }
    } else {
        let existing = ctx.db.faction_wins().owner().find(owner);
        let update = existing.is_some();
        let mut row = existing.unwrap_or(FactionWins {owner,sith:0,rebel:0,imperial:0});
        let frontier = match index { 1 => &mut row.sith, 2 => &mut row.rebel, _ => &mut row.imperial };
        if *frontier + 1 == chapter {
            *frontier = chapter;
            if update { ctx.db.faction_wins().owner().update(row); }
            else { ctx.db.faction_wins().insert(row); }
        }
    }
    Ok(())
}

const TRAINING_COSTS: [u32; 4] = [100, 240, 480, 800];
const CAREERS: [&str; 4] = ["jedi", "sith", "rebel", "imperial"];

#[spacetimedb::table(accessor=training,private)]
pub struct Training {
    #[primary_key]
    owner: Identity,
    ranks: Vec<u32>,
}

fn discipline(role: &str) -> Result<usize, String> {
    CAREERS.iter().position(|id| *id == role).ok_or_else(|| "Unknown campaign discipline".into())
}

fn training_spent(ranks: &[u32]) -> u32 {
    ranks.iter().map(|rank| TRAINING_COSTS.iter().take(*rank as usize).sum::<u32>()).sum()
}

#[spacetimedb::reducer]
pub fn train_campaign_skill(ctx: &ReducerContext, role: String, branch: u8, rank: u32) -> Result<(), String> {
    let owner = ctx.sender();
    let seat = ctx.db.seat().owner().find(owner).ok_or("unassigned identity")?;
    if seat.online { return Err("Leave the duel before training".into()); }
    let first = discipline(&role)? * 2;
    if branch > 1 || !(1..=4).contains(&rank) { return Err("Unknown skill box".into()); }
    let existing = ctx.db.training().owner().find(owner);
    let mut ranks = existing.as_ref().map_or_else(|| vec![0; 8], |t| t.ranks.clone());
    let index = first + usize::from(branch);
    if ranks[index] >= rank { return Ok(()); }
    if rank != ranks[index]+1 { return Err("Train the preceding box first".into()); }
    let wins = frontiers(ctx.db.career().owner().find(owner), ctx.db.faction_wins().owner().find(owner));
    let earned = campaign_xp(wins[first / 2]);
    ranks[index] = rank;
    if training_spent(&ranks[first..first+2]) > earned { return Err("Insufficient career XP".into()); }
    let row = Training {owner, ranks};
    if existing.is_some() { ctx.db.training().owner().update(row); }
    else { ctx.db.training().insert(row); }
    Ok(())
}

#[derive(SpacetimeType)]
pub struct CareerProgress { completed: u8, earned_xp: u32, ranks: Vec<u32>, costs: Vec<u32>, disciplines: Vec<String> }

// First clears award 100 XP, then 20 more per chapter. The saved frontier
// also credits existing careers and makes retries idempotent.
fn campaign_xp(completed: u8) -> u32 {
    let chapters = u32::from(completed);
    chapters * (90 + 10 * chapters)
}

#[spacetimedb::view(accessor=career_progress,public)]
pub fn career_progress(ctx: &ViewContext) -> Vec<CareerProgress> {
    if ctx.db.seat().owner().find(ctx.sender()).is_none() { return vec![]; }
    let completed = ctx.db.career().owner().find(ctx.sender()).map_or(0, |c| c.completed);
    let ranks = ctx.db.training().owner().find(ctx.sender()).map_or_else(|| vec![0; 8], |t| t.ranks);
    vec![CareerProgress { completed, earned_xp: campaign_xp(completed), ranks, costs: TRAINING_COSTS.to_vec(), disciplines: CAREERS.iter().map(|id| (*id).to_owned()).collect() }]
}

#[derive(SpacetimeType)]
pub struct FactionProgress {
    discipline: String,
    completed: u8,
    earned_xp: u32,
    ranks: Vec<u32>,
    costs: Vec<u32>,
    disciplines: Vec<String>,
}

#[spacetimedb::view(accessor=faction_career_progress,public)]
pub fn faction_career_progress(ctx: &ViewContext) -> Vec<FactionProgress> {
    let owner = ctx.sender();
    if ctx.db.seat().owner().find(owner).is_none() { return vec![]; }
    let wins = frontiers(ctx.db.career().owner().find(owner), ctx.db.faction_wins().owner().find(owner));
    let ranks = ctx.db.training().owner().find(owner).map_or_else(|| vec![0; 8], |t| t.ranks);
    CAREERS.iter().zip(wins).map(|(role, completed)| FactionProgress {
        discipline: (*role).into(), completed, earned_xp: campaign_xp(completed), ranks: ranks.clone(),
        costs: TRAINING_COSTS.to_vec(), disciplines: CAREERS.iter().map(|id| (*id).into()).collect(),
    }).collect()
}

#[spacetimedb::reducer]
pub fn enter_campaign(ctx: &ReducerContext, pack: String, chapter: u8) -> Result<(), String> {
    enter_campaign_role(ctx, pack, chapter, "jedi".into())
}

#[spacetimedb::reducer]
pub fn enter_campaign_role(ctx: &ReducerContext, pack: String, chapter: u8, role: String) -> Result<(), String> {
    let index = discipline(&role)? * 2;
    let owner = ctx.sender();
    let completed = frontiers(ctx.db.career().owner().find(owner), ctx.db.faction_wins().owner().find(owner))[index / 2];
    if !(1..=12).contains(&chapter) || chapter > completed + 1 { return Err("Duel is locked".into()); }
    enter_session(ctx, pack, None, Some(chapter))?;
    let mut arena = ctx.db.arena().id().find(0).ok_or("missing arena")?;
    let mut state: serde_json::Value = serde_json::from_str(&arena.state).map_err(|_| "invalid campaign")?;
    if let Some(prior) = state["discipline"].as_str() {
        if prior != role { return Err("Leave the duel before switching disciplines".into()); }
    }
    let ranks = ctx.db.training().owner().find(ctx.sender()).map_or([0;2], |t| [t.ranks[index], t.ranks[index+1]]);
    state["discipline"] = json!(role);
    state["training"] = json!(ranks);
    arena.state = state.to_string();
    ctx.db.arena().id().update(arena);
    Ok(())
}

fn enter_session(ctx: &ReducerContext, pack: String, format: Option<&str>, chapter: Option<u8>) -> Result<(), String> {
    let venue = ctx.db.venue().id().find(0);
    let required_pack = match chapter {
        Some(2 | 5 | 8) => "jk2-survivor-infirmary",
        Some(3 | 6 | 9 | 11 | 12) => "jk2-survivor-starport",
        Some(_) => "jk2-survivor-v1",
        None => venue.as_ref().map_or("jk2-survivor-v1", |v| v.pack.as_str()),
    };
    if pack != required_pack || (chapter.is_some() && venue.is_some()) {
        return Err("wrong pack".into());
    }
    let mut p = ctx
        .db
        .seat()
        .owner()
        .find(ctx.sender())
        .ok_or("unassigned identity")?;
    expire_sessions(ctx, ctx.timestamp.to_micros_since_unix_epoch());
    let mut arena = ctx.db.arena().id().find(0).ok_or("missing arena")?;
    let state: serde_json::Value = serde_json::from_str(&arena.state).map_err(|_| "invalid checkpoint")?;
    let previous = state.get("versus").and_then(|v| v.as_str());
    let occupied = ctx.db.seat().iter().any(|seat| seat.online);
    let prior_chapter = state.get("campaign").and_then(|v| v.as_u64());
    if occupied && (previous != format || prior_chapter != chapter.map(u64::from)
        || (chapter.is_some() && state["career_seat"].as_u64() != Some(u64::from(p.slot)))) {
        return Err("A different match is already running in this venue".into());
    }
    if !occupied && (format.is_some() || previous.is_some() || chapter.is_some() || prior_chapter.is_some()) {
        arena.state = if let Some(n) = chapter {
            json!({"campaign":n,"career_seat":p.slot}).to_string()
        } else { format.map_or_else(|| "{}".into(), |id| json!({"versus": id}).to_string()) };
        arena.actors.clear();
        arena.trails.clear();
        arena.caption = "Waiting for players".into();
        ctx.db.arena().id().update(arena);
    }
    p.epoch = p.epoch.checked_add(1).ok_or("epoch exhausted")?;
    p.seen = ctx.timestamp.to_micros_since_unix_epoch();
    p.seq = 0;
    ctx.db.lower_pose().slot().delete(p.slot);
    ctx.db.contact().slot().delete(p.slot);
    ctx.db.saber_source().slot().delete(p.slot);
    ctx.db.saber_velocity().slot().delete(p.slot);
    ctx.db.last_bolt_hit().slot().delete(p.slot);
    p.inputs.clear();
    p.online = true;
    if ctx.db.lease_clock().count() == 0 {
        ctx.db.lease_clock().try_insert(LeaseClock {
            id: 0,
            scheduled_at: std::time::Duration::from_millis(250).into(),
        })?;
    }
    ctx.db.seat().slot().update(p);
    presence_changed(ctx);
    Ok(())
}
#[spacetimedb::reducer]
pub fn leave(ctx: &ReducerContext, epoch: u64) -> Result<(), String> {
    let mut p = lease(ctx, epoch)?;
    p.online = false;
    p.inputs.clear();
    ctx.db.seat().slot().update(p);
    presence_changed(ctx);
    Ok(())
}
#[spacetimedb::reducer]
pub fn input(
    ctx: &ReducerContext,
    epoch: u64,
    seq: u64,
    forward: i8,
    side: i8,
    turn: i8,
    look: i16,
    pitch: i16,
    button: String,
) -> Result<(), String> {
    let mut p = lease(ctx, epoch)?;
    if p.seq.checked_add(1) != Some(seq)
        || ![forward, side, turn].iter().all(|v| (-1..=1).contains(v))
        || ![look, pitch].iter().all(|v| (-1800..=1800).contains(v))
        || !matches!(
            button.as_str(),
            "" | "attack" | "switch" | "guard" | "secondary" | "release-charge" | "jump" | "restart"
        )
    {
        return Err("invalid input".into());
    }
    if p.inputs.len() >= 64 {
        return Err("simulation input backlog".into());
    }
    p.inputs.push(Input {
        seq,
        forward,
        side,
        turn,
        look,
        pitch,
        button,
    });
    p.seq = seq;
    p.seen = ctx.timestamp.to_micros_since_unix_epoch();
    ctx.db.seat().slot().update(p);
    Ok(())
}

#[derive(SpacetimeType)]
pub struct Work {
    snapshot: String,
}
#[spacetimedb::view(accessor=simulation_work,public)]
pub fn work(ctx: &ViewContext) -> Vec<Work> {
    let Some(a) = ctx.db.arena().id().find(0) else {
        return vec![];
    };
    if a.worker != Some(ctx.sender()) {
        return vec![];
    }
    let seats = PLAYER_SLOTS.into_iter()
        .filter_map(|slot| ctx.db.seat().slot().find(slot))
        .filter(|s| s.online)
        .map(|s| {
            let short_preset = ctx.db.costume().slot().find(s.slot)
                .map(|c| c.selection)
                .filter(|selection| matches!(selection.as_str(), "jawa" | "ewok"));
            json!({"slot":s.slot,"epoch":s.epoch,"seq":s.seq,"inputs":s.inputs,
                   "short_rig":short_preset.is_some(),"short_preset":short_preset})
        })
        .collect::<Vec<_>>();
    if seats.is_empty() {
        return vec![];
    }
    vec![Work {
        snapshot: json!({"revision":a.revision,"state":a.state,"seats":seats}).to_string(),
    }]
}
#[derive(Deserialize)]
struct Output {
    actors: Vec<Actor>,
    #[serde(default)]
    bolt_trail_count: u8,
    #[serde(default)]
    contacts: Vec<FrameContact>,
    #[serde(default)]
    lower_poses: Vec<LowerPose>,
    caption: String,
    trails: Vec<Vec<f32>>,
}
#[spacetimedb::table(accessor=bolt_trails,private)]
pub struct BoltTrails {
    #[primary_key]
    id: u8,
    count: u8,
}
#[derive(Deserialize)]
#[spacetimedb::table(accessor=contact,private)]
pub struct Contact {
    #[primary_key]
    slot: u8,
    tick: u64,
    x: f32,
    y: f32,
    z: f32,
}
#[derive(Deserialize)]
struct FrameContact {
    #[serde(flatten)]
    contact: Contact,
    #[serde(default)]
    saber_source: u8,
    #[serde(default)]
    bolt_direction: Option<[f32; 3]>,
    #[serde(default)]
    saber_velocity: Option<[f32; 3]>,
    #[serde(default)]
    saber_age_ms: u16,
}
#[spacetimedb::table(accessor=saber_source,private)]
pub struct SaberSource {
    #[primary_key]
    slot: u8,
    source: u8,
}
#[spacetimedb::table(accessor=saber_velocity,private)]
pub struct SaberVelocity {
    #[primary_key]
    slot: u8,
    velocity: Vec<f32>,
    age_ms: u16,
}
#[spacetimedb::table(accessor=last_bolt_hit,private)]
pub struct LastBoltHit {
    #[primary_key]
    slot: u8,
    segment: Vec<f32>,
}

#[derive(Deserialize)]
#[spacetimedb::table(accessor=lower_pose,private)]
pub struct LowerPose {
    #[primary_key]
    slot: u8,
    clip: String,
    serial: u64,
    elapsed_ms: u32,
    duration_ms: u32,
}
#[spacetimedb::reducer]
pub fn commit_frame(
    ctx: &ReducerContext,
    revision: u64,
    acks: Vec<u64>,
    state: String,
    output: String,
) -> Result<(), String> {
    let mut a = ctx.db.arena().id().find(0).ok_or("missing realm")?;
    if a.worker != Some(ctx.sender()) {
        return Err("simulation identity required".into());
    }
    let now = ctx.timestamp.to_micros_since_unix_epoch();
    if revision != a.revision || now - a.last_step < 40_000 {
        return Err("stale or early frame".into());
    }
    if !matches!(acks.len(), 2 | 4) || state.len() > 65536 || output.len() > 32768 {
        return Err("frame budget".into());
    }
    if expire_sessions(ctx, now) {
        return Ok(());
    }
    let frame: Output = serde_json::from_str(&output).map_err(|_| "invalid scene")?;
    if frame.actors.len() > 32
        || frame.contacts.len() > frame.actors.len()
        || frame.caption.len() > 160
        || frame.trails.len() > 32
        || usize::from(frame.bolt_trail_count) > frame.trails.len()
        || frame
            .trails
            .iter()
            .any(|v| v.len() != 6 || v.iter().any(|n| !n.is_finite() || n.abs() > 128.))
    {
        return Err("invalid scene bounds".into());
    }
    let mut ids = std::collections::BTreeSet::new();
    for actor in &frame.actors {
        if !(1..=32).contains(&actor.slot)
            || !ids.insert(actor.slot)
            || actor.style > if PLAYER_SLOTS.contains(&actor.slot) { 1 } else { 4 }
            || actor.clip.len() > 48
            || ![actor.x, actor.y, actor.z, actor.yaw, actor.pitch]
                .iter()
                .all(|n| n.is_finite() && n.abs() <= 128.)
        {
            return Err("invalid actor".into());
        }
    }
    for mut s in ctx.db.seat().iter().collect::<Vec<_>>() {
        let index = PLAYER_SLOTS.iter().position(|&slot| slot == s.slot).ok_or("unknown seat")?;
        let ack = if let Some(&ack) = acks.get(index) { ack } else if !s.online { 0 } else { return Err("missing seat acknowledgement".into()); };
        if s.online != ids.contains(&s.slot) || ack > s.seq {
            return Err("invalid frame membership".into());
        }
        s.inputs.retain(|i| i.seq > ack);
        ctx.db.seat().slot().update(s);
    }
    // Retain the damaging segment across missed presentations. A heal, a new
    // wound, a seat re-entry or disappearance invalidates the previous cause.
    for hit in ctx.db.last_bolt_hit().iter().collect::<Vec<_>>() {
        let health = |actors: &[Actor]| actors.iter().find(|p| p.slot == hit.slot).map(|p| p.health);
        if !ids.contains(&hit.slot) || health(&a.actors) != health(&frame.actors) {
            ctx.db.last_bolt_hit().slot().delete(hit.slot);
        }
    }
    let mut contact_slots = std::collections::BTreeSet::new();
    for FrameContact { contact, saber_source, bolt_direction, saber_velocity, saber_age_ms } in frame.contacts {
        if !ids.contains(&contact.slot) || !contact_slots.insert(contact.slot)
            || saber_source > 32 || saber_source == contact.slot
            || [contact.x, contact.y, contact.z].iter().any(|v| !v.is_finite() || v.abs() > 128.) {
            return Err("invalid contact".into());
        }
        if let Some(direction) = bolt_direction {
            let length_sq = direction.iter().map(|n| n * n).sum::<f32>();
            if saber_source != 0 || !(0.99..=1.01).contains(&length_sq) {
                return Err("invalid bolt direction".into());
            }
            if let Some(old) = a.actors.iter().find(|p| p.slot == contact.slot)
                && frame.actors.iter().any(|p| p.slot == contact.slot && p.health < old.health)
            {
                let end = [contact.x, contact.y, contact.z];
                let segment = frame.trails[..usize::from(frame.bolt_trail_count)].iter()
                    .find(|ray| {
                        if ray[3..] != end { return false; }
                        let delta = [end[0] - ray[0], end[1] - ray[1], end[2] - ray[2]];
                        let along = delta.iter().zip(direction).map(|(v, d)| v * d).sum::<f32>();
                        along > 0. && along * along >= 0.999 * length_sq * delta.iter().map(|v| v * v).sum::<f32>()
                    }).cloned()
                    .unwrap_or_else(|| {
                        // A shot starting inside the capsule has no visible flight.
                        // Preserve its heading over a short segment at the contact.
                        let mut segment = end.iter().zip(direction).map(|(p, d)| (p - 0.05 * d).clamp(-128., 128.)).collect::<Vec<_>>();
                        segment.extend(end);
                        segment
                    });
                ctx.db.last_bolt_hit().insert(LastBoltHit { slot: contact.slot, segment });
            }
        }
        let prior_velocity = ctx.db.saber_velocity().slot().find(contact.slot);
        if let Some(velocity) = saber_velocity {
            if saber_source == 0 || saber_age_ms > 150 || velocity.iter().any(|v| !v.is_finite() || v.abs() > 128.) {
                return Err("invalid saber velocity".into());
            }
            let row = SaberVelocity { slot: contact.slot, velocity: velocity.to_vec(), age_ms: saber_age_ms };
            match prior_velocity {
                Some(old) if old.velocity != velocity || old.age_ms != saber_age_ms => { ctx.db.saber_velocity().slot().update(row); }
                None => { ctx.db.saber_velocity().insert(row); }
                _ => {}
            }
        } else if prior_velocity.is_some() {
            ctx.db.saber_velocity().slot().delete(contact.slot);
        }
        let prior = ctx.db.saber_source().slot().find(contact.slot);
        if saber_source == 0 {
            if prior.is_some() { ctx.db.saber_source().slot().delete(contact.slot); }
        } else if prior.as_ref().is_none_or(|s| s.source != saber_source) {
            let row = SaberSource { slot: contact.slot, source: saber_source };
            if prior.is_some() { ctx.db.saber_source().slot().update(row); }
            else { ctx.db.saber_source().insert(row); }
        }
        if ctx.db.contact().slot().find(contact.slot).is_some() {
            ctx.db.contact().slot().update(contact);
        } else {
            ctx.db.contact().insert(contact);
        }
    }
    for old in ctx.db.contact().iter().collect::<Vec<_>>() {
        if !contact_slots.contains(&old.slot) {
            ctx.db.contact().slot().delete(old.slot);
            ctx.db.saber_source().slot().delete(old.slot);
            ctx.db.saber_velocity().slot().delete(old.slot);
        }
    }
    let mut lower_slots = std::collections::BTreeSet::new();
    for pose in frame.lower_poses {
        if !PLAYER_SLOTS.contains(&pose.slot) || !ids.contains(&pose.slot)
            || !lower_slots.insert(pose.slot) || pose.clip.is_empty() || pose.clip.len() > 48
            || pose.duration_ms == 0 || pose.elapsed_ms >= pose.duration_ms {
            return Err("invalid lower pose".into());
        }
        if ctx.db.lower_pose().slot().find(pose.slot).is_some() {
            ctx.db.lower_pose().slot().update(pose);
        } else {
            ctx.db.lower_pose().insert(pose);
        }
    }
    for slot in PLAYER_SLOTS {
        if !lower_slots.contains(&slot) {
            ctx.db.lower_pose().slot().delete(slot);
        }
    }
    a.revision += 1;
    a.last_step = now;
    if a.state.contains("\"campaign\"") {
        let old: serde_json::Value = serde_json::from_str(&a.state).map_err(|_| "invalid campaign")?;
        let next: serde_json::Value = serde_json::from_str(&state).map_err(|_| "invalid campaign frame")?;
        if old["discipline"] != next["discipline"] || old["training"] != next["training"] || old["campaign"] != next["campaign"] || old["career_seat"] != next["career_seat"] { return Err("campaign changed".into()); }
        if old["phase"] == "fighting" && next["phase"] == "finished" {
            let chapter = old["campaign"].as_u64().ok_or("missing chapter")? as u8;
            let slot = old["career_seat"].as_u64().ok_or("missing fighter")? as u8;
            let seat = ctx.db.seat().slot().find(slot).ok_or("missing seat")?;
            if !seat.online || !frame.actors.iter().any(|p| p.slot == slot && p.health > 0)
                || !a.actors.iter().any(|p| p.slot == 3 && p.health > 0)
                || !frame.actors.iter().any(|p| p.slot == 3 && p.health == 0) {return Err("invalid duel outcome".into());}
            record_clear(ctx, seat.owner, old["discipline"].as_str().unwrap_or("jedi"), chapter)?;
        }
    }
    a.state = state;
    a.actors = frame.actors;
    a.caption = frame.caption;
    a.trails = frame.trails;
    let count = frame.bolt_trail_count;
    if let Some(previous) = ctx.db.bolt_trails().id().find(0) {
        if previous.count != count {
            ctx.db.bolt_trails().id().update(BoltTrails { id: 0, count });
        }
    } else if count > 0 {
        ctx.db.bolt_trails().insert(BoltTrails { id: 0, count });
    }
    ctx.db.arena().id().update(a);
    Ok(())
}
#[derive(SpacetimeType)]
pub struct ContactSceneRow {
    slot: u8,
    actor: Avatar,
    saber_source: u8,
}

#[spacetimedb::view(accessor=action_contact_scene,public,primary_key=slot)]
pub fn contact_scene(ctx: &ViewContext) -> Vec<ContactSceneRow> {
    scene(ctx).into_iter().map(|actor| {
        let slot = actor.slot;
        let saber_source = if actor.contact_point.is_empty() { 0 } else {
            ctx.db.saber_source().slot().find(slot).map_or(0, |s| s.source)
        };
        ContactSceneRow { slot, actor, saber_source }
    }).collect()
}

#[derive(SpacetimeType)]
pub struct ImpactSceneRow {
    slot: u8,
    actor: Avatar,
    saber_source: u8,
    bolt: Vec<f32>,
}

#[spacetimedb::view(accessor=action_impact_scene,public,primary_key=slot)]
pub fn impact_scene(ctx: &ViewContext) -> Vec<ImpactSceneRow> {
    contact_scene(ctx).into_iter().map(|ContactSceneRow { slot, actor, saber_source }| {
        let bolt = ctx.db.last_bolt_hit().slot().find(slot).map_or_else(Vec::new, |hit| hit.segment);
        ImpactSceneRow { slot, actor, saber_source, bolt }
    }).collect()
}

#[derive(SpacetimeType)]
pub struct StrikeSceneRow {
    slot: u8,
    actor: Avatar,
    saber_source: u8,
    bolt: Vec<f32>,
    saber_velocity: Vec<f32>,
    saber_age_ms: u16,
}

#[spacetimedb::view(accessor=action_strike_scene,public,primary_key=slot)]
pub fn strike_scene(ctx: &ViewContext) -> Vec<StrikeSceneRow> {
    impact_scene(ctx).into_iter().map(|ImpactSceneRow { slot, actor, saber_source, bolt }| {
        let (saber_velocity, saber_age_ms) = if saber_source == 0 { (Vec::new(), 0) } else {
            ctx.db.saber_velocity().slot().find(slot).map_or_else(|| (Vec::new(), 0), |v| (v.velocity, v.age_ms))
        };
        StrikeSceneRow { slot, actor, saber_source, bolt, saber_velocity, saber_age_ms }
    }).collect()
}

#[derive(SpacetimeType)]
pub struct Avatar {
    slot: u8,
    mine: bool,
    costume: String,
    epoch: u64,
    x: f32,
    y: f32,
    z: f32,
    yaw: f32,
    health: u8,
    energy: u8,
    style: u8,
    clip: String,
    serial: u64,
    elapsed_ms: u32,
    duration_ms: u32,
    prop_distance: f32,
    prop_height: f32,
    prop_roll: f32,
    pitch: f32,
    caption: String,
    trails: Vec<Vec<f32>>,
    lower_clip: String,
    lower_serial: u64,
    lower_elapsed_ms: u32,
    lower_duration_ms: u32,
    contact_tick: u64,
    contact_point: Vec<f32>,
    bolt_trail_count: u8,
}
#[spacetimedb::view(accessor=action_scene,public,primary_key=slot)]
pub fn scene(ctx: &ViewContext) -> Vec<Avatar> {
    let Some(me) = ctx
        .db
        .seat()
        .owner()
        .find(ctx.sender())
        .filter(|s| s.online)
    else {
        return vec![];
    };
    let a = ctx.db.arena().id().find(0).unwrap();
    let mut actors = a.actors;
    actors.retain(|p| !PLAYER_SLOTS.contains(&p.slot) || ctx.db.seat().slot().find(p.slot).is_some_and(|s| s.online));
    if !actors.iter().any(|p| p.slot == me.slot) {
        actors.push(Actor {
            slot: me.slot,
            x: 0.,
            y: 0.,
            z: 0.,
            yaw: 0.,
            health: 100,
            energy: 100,
            style: 0,
            clip: "idle".into(),
            serial: 0,
            elapsed_ms: 0,
            duration_ms: 0,
            pitch: 0.,
        });
    }
    actors
        .into_iter()
        .map(|p| {
            let mine = p.slot == me.slot;
            let lower = ctx.db.lower_pose().slot().find(p.slot);
            let contact = ctx.db.contact().slot().find(p.slot);
            Avatar {
                slot: p.slot,
                costume: if PLAYER_SLOTS.contains(&p.slot) {ctx.db.costume().slot().find(p.slot).map_or_else(String::new, |c| c.selection)} else {String::new()},
                mine,
                epoch: if mine { me.epoch } else { 0 },
                x: p.x,
                y: p.y,
                z: p.z,
                yaw: p.yaw,
                health: p.health,
                energy: p.energy,
                style: p.style,
                clip: p.clip,
                serial: p.serial,
                elapsed_ms: p.elapsed_ms,
                duration_ms: p.duration_ms,
                prop_distance: 0.,
                prop_height: 0.,
                prop_roll: 0.,
                pitch: p.pitch,
                caption: if mine {
                    a.caption.clone()
                } else {
                    String::new()
                },
                trails: if mine { a.trails.clone() } else { vec![] },
                lower_serial: lower.as_ref().map_or(0, |l| l.serial),
                lower_elapsed_ms: lower.as_ref().map_or(0, |l| l.elapsed_ms),
                lower_duration_ms: lower.as_ref().map_or(0, |l| l.duration_ms),
                lower_clip: lower.map_or_else(String::new, |l| l.clip),
                contact_tick: contact.as_ref().map_or(0, |c| c.tick),
                contact_point: contact.map_or_else(Vec::new, |c| vec![c.x, c.y, c.z]),
                bolt_trail_count: if mine { ctx.db.bolt_trails().id().find(0).map_or(0, |b| b.count) } else { 0 },
            }
        })
        .collect()
}
