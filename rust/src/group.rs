//! Rust backend of the hit grouper.
//!
//! Implements `group_hits`, with exactly the same interface and results as
//! `group_hits` in `pixie16/group/_python_backend.py` (see its docstring).

use numpy::{PyArray1, PyArray2, PyArrayMethods, PyReadonlyArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;

const OUTSIDE: usize = 0;
const VERIFIED: usize = 1;
const TW_GROUPS: usize = 2;
const TW_HITS: usize = 3;
const DUP_GROUPS: usize = 4;
const DUP_HITS: usize = 5;
const N_COUNTERS: usize = 6;

struct Params {
    members: u32,
    window: i128,
    n_carried: usize,
    extend_mask: u32,
    extend_window: i128,
    extend_reference: i64,
}

struct Output {
    index: Vec<i64>,
    closed_at: Vec<i64>,
    pending: Vec<i64>,
    counts: [i64; N_COUNTERS],
    first: [i64; N_COUNTERS],
}

struct State {
    cur: Vec<usize>,
    hit: [i64; 16],
    mask: usize,
    tmin: u64,
}

impl State {
    fn add(&mut self, i: usize, c: usize, t: u64) {
        if self.cur.is_empty() || t < self.tmin {
            self.tmin = t;
        }
        self.cur.push(i);
        self.hit[c] = i as i64;
        self.mask |= 1 << c;
    }

    fn drop_group(&mut self) {
        self.cur.clear();
        self.hit = [-1; 16];
        self.mask = 0;
    }
}

fn count(out: &mut Output, k: usize, i: usize, value: i64) {
    out.counts[k] += value;
    if out.first[k] < 0 {
        out.first[k] = i as i64;
    }
}

fn close(out: &mut Output, s: &mut State, i: usize) {
    count(out, VERIFIED, i, 1);
    out.index.extend_from_slice(&s.hit);
    out.closed_at.push(i as i64);
    s.drop_group();
}

fn run(ch: &[u8], ts: &[u64], ok: &[bool], p: &Params) -> Output {
    let n = ch.len();
    let mut out = Output {
        index: Vec::new(),
        closed_at: Vec::new(),
        pending: Vec::new(),
        counts: [0; N_COUNTERS],
        first: [-1; N_COUNTERS],
    };
    let mut s = State {
        cur: Vec::with_capacity(16),
        hit: [-1; 16],
        mask: 0,
        tmin: 0,
    };
    for i in 0..p.n_carried {
        s.add(i, (ch[i] & 0xF) as usize, ts[i]);
    }
    for i in p.n_carried..n {
        let c = (ch[i] & 0xF) as usize;
        let bit = 1usize << c;
        if p.members as usize & bit == 0 {
            count(&mut out, OUTSIDE, i, 1);
            continue;
        }
        let t = ts[i];
        if ok[s.mask] {
            if p.extend_mask as usize & bit != 0 && s.mask & bit == 0 {
                let reference = if p.extend_reference < 0 {
                    Some(s.tmin)
                } else {
                    let h = s.hit[p.extend_reference as usize];
                    if h >= 0 {
                        Some(ts[h as usize])
                    } else {
                        None
                    }
                };
                if let Some(r) = reference {
                    if (t.abs_diff(r) as i128) <= p.extend_window {
                        s.add(i, c, t);
                        continue;
                    }
                }
            }
            close(&mut out, &mut s, i);
        }
        if s.mask & bit == 0 {
            if !s.cur.is_empty() && (t.abs_diff(s.tmin) as i128) > p.window {
                let size = s.cur.len() as i64;
                count(&mut out, TW_GROUPS, i, 1);
                count(&mut out, TW_HITS, i, size);
                s.drop_group();
            }
        } else {
            let size = s.cur.len() as i64;
            count(&mut out, DUP_GROUPS, i, 1);
            count(&mut out, DUP_HITS, i, size);
            s.drop_group();
        }
        s.add(i, c, t);
    }
    if ok[s.mask] {
        close(&mut out, &mut s, n);
    }
    out.pending = s.cur.iter().map(|&i| i as i64).collect();
    out
}

/// Group hits into coincidences.
///
/// Same arguments and result as `group_hits` in `group/_python_backend.py`.
#[pyfunction]
#[pyo3(signature = (channel, timestamp, allowed, members, window, n_carried=0,
                    extend_mask=0, extend_window=0, extend_reference=-1))]
#[allow(clippy::too_many_arguments)]
pub fn group_hits<'py>(
    py: Python<'py>,
    channel: PyReadonlyArray1<'py, u8>,
    timestamp: PyReadonlyArray1<'py, u64>,
    allowed: PyReadonlyArray1<'py, bool>,
    members: u32,
    window: i64,
    n_carried: usize,
    extend_mask: u32,
    extend_window: i64,
    extend_reference: i64,
) -> PyResult<Bound<'py, PyDict>> {
    let ch = channel.as_slice()?;
    let ts = timestamp.as_slice()?;
    let ok = allowed.as_slice()?;
    if ch.len() != ts.len() {
        return Err(PyValueError::new_err(
            "channel and timestamp must have the same length",
        ));
    }
    if ok.len() != 65536 {
        return Err(PyValueError::new_err("allowed must have 65536 entries"));
    }
    if n_carried > ch.len() {
        return Err(PyValueError::new_err(
            "n_carried must be between 0 and the number of hits",
        ));
    }
    if extend_reference > 15 {
        return Err(PyValueError::new_err(
            "extend_reference must be a channel or -1",
        ));
    }
    let p = Params {
        members,
        window: window as i128,
        n_carried,
        extend_mask,
        extend_window: extend_window as i128,
        extend_reference,
    };
    let o = py.detach(|| run(ch, ts, ok, &p));

    let n_groups = o.closed_at.len();
    let index = PyArray1::from_vec(py, o.index).reshape([n_groups, 16])?;
    let index: Bound<'py, PyArray2<i64>> = index;
    let out = PyDict::new(py);
    out.set_item("index", index)?;
    out.set_item("closed_at", PyArray1::from_vec(py, o.closed_at))?;
    out.set_item("pending", PyArray1::from_vec(py, o.pending))?;
    out.set_item("counts", PyArray1::from_vec(py, o.counts.to_vec()))?;
    out.set_item("first", PyArray1::from_vec(py, o.first.to_vec()))?;
    Ok(out)
}
