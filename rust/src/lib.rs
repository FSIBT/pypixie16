//! Rust backends of the pypixie16 columnar list-mode decoder and of the
//! hit grouper (`group.rs`).
//!
//! Implements `decode_words`, with exactly the same interface and results
//! as `decode_words` in `pixie16/read/list_mode/_python_backend.py` (see
//! its docstring for the format of the result). The Python layer in
//! `columnar.py` builds tables and error messages from it.

use numpy::{PyArray1, PyReadonlyArray1, PyReadwriteArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;

mod group;

const ERROR_HEADER_LENGTH: u32 = 1;
const ERROR_EVENT_LENGTH: u32 = 2;
const ERROR_INCONSISTENT: u32 = 3;

const TABLE_SIZE: usize = 4096;
const LENGTH_MASK: u32 = 0x7FFFF; // header length (5 bits), event length (14 bits)

// optional groups, as bit flags
const ESUM: u8 = 1;
const QDC: u8 = 2;
const EXT: u8 = 4;

/// Groups present for each header length; 0xFF marks an invalid length.
const GROUPS: [u8; 32] = {
    let mut g = [0xFFu8; 32];
    g[4] = 0;
    g[6] = EXT;
    g[8] = ESUM;
    g[10] = ESUM | EXT;
    g[12] = QDC;
    g[14] = QDC | EXT;
    g[16] = ESUM | QDC;
    g[18] = ESUM | QDC | EXT;
    g
};

/// (kind, offset, header length, event length, expected header length,
/// expected event length)
type DecodeError = (u32, usize, u32, u32, u32, u32);

struct Walk {
    offsets: Vec<usize>,
    end: usize,
    groups: u8,
    trace_words: usize,
}

/// Find the start of every complete event and check the headers.
fn walk(
    w: &[u32],
    table: &mut [u32; TABLE_SIZE],
    check_consistency: bool,
    max_events: Option<usize>,
) -> Result<Walk, DecodeError> {
    let n = w.len();
    let mut offsets = Vec::new();
    let mut pos = 0usize;
    let mut groups = 0u8;
    let mut trace_words = 0usize;
    while pos < n {
        if let Some(m) = max_events {
            if offsets.len() >= m {
                break;
            }
        }
        let w0 = w[pos];
        let event_length = (w0 >> 17) & 0x3FFF;
        let header_length = (w0 >> 12) & 0x1F;
        let g = GROUPS[header_length as usize];
        if g == 0xFF {
            return Err((ERROR_HEADER_LENGTH, pos, header_length, event_length, 0, 0));
        }
        if event_length < header_length {
            return Err((ERROR_EVENT_LENGTH, pos, header_length, event_length, 0, 0));
        }
        let length = event_length as usize;
        if pos + length > n {
            break; // incomplete event at the end
        }
        if check_consistency {
            let key = (w0 & 0xFFF) as usize;
            let lengths = (w0 >> 12) & LENGTH_MASK;
            let first = table[key];
            if first == 0 {
                table[key] = lengths;
            } else if first != lengths {
                return Err((
                    ERROR_INCONSISTENT,
                    pos,
                    header_length,
                    event_length,
                    first & 0x1F,
                    first >> 5,
                ));
            }
        }
        groups |= g;
        trace_words += (event_length - header_length) as usize;
        offsets.push(pos);
        pos += length;
    }
    Ok(Walk {
        offsets,
        end: pos,
        groups,
        trace_words,
    })
}

/// All decoded columns.
#[derive(Default)]
struct Columns {
    channel: Vec<u8>,
    slot: Vec<u8>,
    crate_: Vec<u8>,
    header_length: Vec<u8>,
    event_length: Vec<u16>,
    pileup: Vec<bool>,
    timestamp: Vec<u64>,
    cfd_error: Vec<bool>,
    cfd_fraction: Vec<f64>,
    energy: Vec<u16>,
    trace_flag: Vec<bool>,
    has_esum: Vec<bool>,
    esum: [Vec<u32>; 3],
    baseline: Vec<f32>,
    has_qdc: Vec<bool>,
    qdc: [Vec<u32>; 8],
    has_ext: Vec<bool>,
    ext_timestamp: Vec<u64>,
    has_trace: Vec<bool>,
    trace_values: Vec<u16>,
    trace_offsets: Vec<i64>,
}

fn decode(w: &[u32], walk: &Walk, clock_ns: u64) -> Columns {
    let n = walk.offsets.len();
    let any = |flag: u8| walk.groups & flag != 0;
    let mut c = Columns::default();
    c.channel.reserve_exact(n);
    c.slot.reserve_exact(n);
    c.crate_.reserve_exact(n);
    c.header_length.reserve_exact(n);
    c.event_length.reserve_exact(n);
    c.pileup.reserve_exact(n);
    c.timestamp.reserve_exact(n);
    c.cfd_error.reserve_exact(n);
    c.cfd_fraction.reserve_exact(n);
    c.energy.reserve_exact(n);
    c.trace_flag.reserve_exact(n);
    if any(ESUM) {
        c.has_esum.reserve_exact(n);
        c.esum.iter_mut().for_each(|v| v.reserve_exact(n));
        c.baseline.reserve_exact(n);
    }
    if any(QDC) {
        c.has_qdc.reserve_exact(n);
        c.qdc.iter_mut().for_each(|v| v.reserve_exact(n));
    }
    if any(EXT) {
        c.has_ext.reserve_exact(n);
        c.ext_timestamp.reserve_exact(n);
    }
    let traces = walk.trace_words > 0;
    if traces {
        c.has_trace.reserve_exact(n);
        c.trace_values.reserve_exact(2 * walk.trace_words);
        c.trace_offsets.reserve_exact(n + 1);
        c.trace_offsets.push(0);
    }

    for &o in &walk.offsets {
        let w0 = w[o];
        let w2 = w[o + 2];
        let w3 = w[o + 3];
        let header_length = (w0 >> 12) & 0x1F;
        let event_length = (w0 >> 17) & 0x3FFF;
        c.channel.push((w0 & 0xF) as u8);
        c.slot.push(((w0 >> 4) & 0xF) as u8);
        c.crate_.push(((w0 >> 8) & 0xF) as u8);
        c.header_length.push(header_length as u8);
        c.event_length.push(event_length as u16);
        c.pileup.push(w0 >> 31 != 0);
        let ticks = (w[o + 1] as u64) | (((w2 & 0xFFFF) as u64) << 32);
        c.timestamp.push(ticks.wrapping_mul(clock_ns));
        let cfd_bits = (w2 >> 29) & 0x7;
        let cfd_time = (w2 >> 16) & 0x1FFF;
        c.cfd_error.push(cfd_bits == 7);
        c.cfd_fraction.push(if cfd_bits == 7 {
            0.0
        } else {
            ((cfd_bits as f64 - 1.0) + cfd_time as f64 / 8192.0) * 2.0
        });
        c.energy.push((w3 & 0xFFFF) as u16);
        c.trace_flag.push(w3 >> 31 != 0);

        let g = GROUPS[header_length as usize];
        let mut p = o + 4;
        if any(ESUM) {
            let has = g & ESUM != 0;
            c.has_esum.push(has);
            for (k, v) in c.esum.iter_mut().enumerate() {
                v.push(if has { w[p + k] } else { 0 });
            }
            c.baseline
                .push(if has { f32::from_bits(w[p + 3]) } else { 0.0 });
            if has {
                p += 4;
            }
        }
        if any(QDC) {
            let has = g & QDC != 0;
            c.has_qdc.push(has);
            for (k, v) in c.qdc.iter_mut().enumerate() {
                v.push(if has { w[p + k] } else { 0 });
            }
            if has {
                p += 8;
            }
        }
        if any(EXT) {
            let has = g & EXT != 0;
            c.has_ext.push(has);
            c.ext_timestamp.push(if has {
                (w[p] as u64) | (((w[p + 1] & 0xFFFF) as u64) << 32)
            } else {
                0
            });
        }
        if traces {
            let start = o + header_length as usize;
            let end = o + event_length as usize;
            c.has_trace.push(end > start);
            for &x in &w[start..end] {
                c.trace_values.push((x & 0xFFFF) as u16);
                c.trace_values.push((x >> 16) as u16);
            }
            c.trace_offsets.push(c.trace_values.len() as i64);
        }
    }
    c
}

/// Walk and decode list-mode words into columns.
///
/// Same arguments and result as `decode_words` in `_python_backend.py`.
#[pyfunction]
#[pyo3(signature = (words, clock_ns, table, check_consistency=true, max_events=None))]
fn decode_words<'py>(
    py: Python<'py>,
    words: PyReadonlyArray1<'py, u32>,
    clock_ns: u64,
    mut table: PyReadwriteArray1<'py, u32>,
    check_consistency: bool,
    max_events: Option<i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let max_events = match max_events {
        Some(m) if m < 0 => return Err(PyValueError::new_err("max_events must not be negative")),
        Some(m) => Some(m as usize),
        None => None,
    };
    let w = words.as_slice()?;
    let table_slice = table.as_slice_mut()?;
    let mut local: [u32; TABLE_SIZE] = table_slice
        .try_into()
        .map_err(|_| PyValueError::new_err("table must have 4096 entries"))?;

    let result = py.detach(|| {
        walk(w, &mut local, check_consistency, max_events)
            .map(|walk| (decode(w, &walk, clock_ns), walk))
    });

    let out = PyDict::new(py);
    let (c, walk) = match result {
        Err(error) => {
            out.set_item("error", error)?;
            return Ok(out);
        }
        Ok(r) => r,
    };
    if check_consistency {
        table_slice.copy_from_slice(&local);
    }
    let n = walk.offsets.len();
    out.set_item("n", n)?;
    out.set_item("consumed", walk.end)?;
    out.set_item("error", py.None())?;
    out.set_item("channel", PyArray1::from_vec(py, c.channel))?;
    out.set_item("slot", PyArray1::from_vec(py, c.slot))?;
    out.set_item("crate", PyArray1::from_vec(py, c.crate_))?;
    out.set_item("header_length", PyArray1::from_vec(py, c.header_length))?;
    out.set_item("event_length", PyArray1::from_vec(py, c.event_length))?;
    out.set_item("pileup", PyArray1::from_vec(py, c.pileup))?;
    out.set_item("timestamp", PyArray1::from_vec(py, c.timestamp))?;
    out.set_item("CFD_error", PyArray1::from_vec(py, c.cfd_error))?;
    out.set_item("CFD_fraction", PyArray1::from_vec(py, c.cfd_fraction))?;
    out.set_item("energy", PyArray1::from_vec(py, c.energy))?;
    out.set_item("trace_flag", PyArray1::from_vec(py, c.trace_flag))?;
    if walk.groups & ESUM != 0 {
        let [trailing, leading, gap] = c.esum;
        out.set_item("has_esum", PyArray1::from_vec(py, c.has_esum))?;
        out.set_item("Esum_trailing", PyArray1::from_vec(py, trailing))?;
        out.set_item("Esum_leading", PyArray1::from_vec(py, leading))?;
        out.set_item("Esum_gap", PyArray1::from_vec(py, gap))?;
        out.set_item("baseline", PyArray1::from_vec(py, c.baseline))?;
    }
    if walk.groups & QDC != 0 {
        out.set_item("has_qdc", PyArray1::from_vec(py, c.has_qdc))?;
        for (k, v) in c.qdc.into_iter().enumerate() {
            out.set_item(format!("QDCSum{k}"), PyArray1::from_vec(py, v))?;
        }
    }
    if walk.groups & EXT != 0 {
        out.set_item("has_ext", PyArray1::from_vec(py, c.has_ext))?;
        out.set_item("ext_timestamp", PyArray1::from_vec(py, c.ext_timestamp))?;
    }
    if walk.trace_words > 0 {
        out.set_item("has_trace", PyArray1::from_vec(py, c.has_trace))?;
        out.set_item("trace_values", PyArray1::from_vec(py, c.trace_values))?;
        out.set_item("trace_offsets", PyArray1::from_vec(py, c.trace_offsets))?;
    }
    Ok(out)
}

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(decode_words, m)?)?;
    m.add_function(wrap_pyfunction!(group::group_hits, m)?)?;
    Ok(())
}
