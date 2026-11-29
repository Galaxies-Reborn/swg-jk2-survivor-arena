//! Validate the portable appearance fields shared with the other arena seat.
use serde::Deserialize;
use std::collections::BTreeMap;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Character {
    race: String,
    sex: String,
    design: Design,
}

#[derive(Default, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Design {
    values: BTreeMap<String, i32>,
    hair: Hair,
    hair_values: BTreeMap<String, i32>,
    clothing: Vec<Piece>,
    scale: Option<f32>,
}

#[derive(Default, Deserialize)]
enum Hair {
    #[default]
    Default,
    Bald,
    Style(String),
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Piece {
    template: String,
    #[serde(default)]
    values: BTreeMap<String, i32>,
}

fn path_component(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'_' | b'-'))
}

fn object(path: &str) -> bool {
    path.len() <= 256 && path.strip_prefix("object/").and_then(|s| s.strip_suffix(".iff"))
        .is_some_and(|s| s.split('/').all(path_component))
}

fn values(map: &BTreeMap<String, i32>, limit: usize) -> bool {
    map.len() <= limit && map.keys().all(|key| {
        key.len() <= 160 && key.strip_prefix("/private/").or_else(|| key.strip_prefix("/shared_owner/"))
            .is_some_and(|s| s.split('/').all(path_component))
    })
}

pub fn validate(selection: &str) -> Result<(), String> {
    if selection.len() > 16384 { return Err("Character recipe exceeds 16 KiB".into()); }
    if matches!(selection, "stormtrooper" | "jedi-male" | "jedi-female" | "ewok" | "jawa") { return Ok(()); }
    let c: Character = serde_json::from_str(selection).map_err(|_| "Invalid character recipe")?;
    let d = c.design;
    if !matches!(c.race.as_str(), "human" | "rodian" | "trandoshan" | "moncal" | "wookiee" | "bothan" | "twilek" | "zabrak" | "ithorian" | "sullustan")
        || !matches!(c.sex.as_str(), "male" | "female")
        || !values(&d.values, 64) || !values(&d.hair_values, 32)
        || matches!(d.hair, Hair::Style(ref id) if !object(id))
        || d.clothing.len() > 16 || !d.clothing.iter().all(|p| object(&p.template) && values(&p.values, 64))
        || d.scale.is_some_and(|scale| !(0.25..=3.).contains(&scale)) {
        return Err("Unsupported character design".into());
    }
    Ok(())
}
