//! Fast 64x36 grayscale grid downsampling and masked frame diffing.

pub const GRID_WIDTH: usize = 64;
pub const GRID_HEIGHT: usize = 36;
pub const GRID_SIZE: usize = GRID_WIDTH * GRID_HEIGHT;

/// A normalized exclusion region in `[0.0, 1.0]` frame coordinates.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RegionMask {
    pub x: f32,
    pub y: f32,
    pub width: f32,
    pub height: f32,
}

impl RegionMask {
    pub fn new(x: f32, y: f32, width: f32, height: f32) -> Self {
        Self {
            x,
            y,
            width,
            height,
        }
    }

    #[inline]
    pub fn contains(&self, nx: f32, ny: f32) -> bool {
        if self.width <= 0.0 || self.height <= 0.0 {
            return false;
        }
        nx >= self.x && nx <= self.x + self.width && ny >= self.y && ny <= self.y + self.height
    }
}

/// Result of comparing two 64x36 grayscale frame grids.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FrameDiffResult {
    /// Fraction of unmasked grid cells whose luma changed by at least `cell_threshold`.
    pub change_ratio: f32,
    /// Normalized bounding box `(x, y, width, height)` in `[0.0, 1.0]` covering changed cells.
    pub changed_rect: Option<(f32, f32, f32, f32)>,
    /// Number of unmasked cells that exceeded `cell_threshold`.
    pub changed_cells: usize,
    /// Total number of unmasked cells evaluated.
    pub total_active_cells: usize,
}

/// Downsample an RGB or BGRA pixel buffer into a 64x36 grayscale grid.
///
/// Uses exact integer BT.601 luma `(77 * R + 150 * G + 29 * B) >> 8` averaged
/// over each cell's pixel span so native and Python fallback outputs match.
pub fn compute_grayscale_grid(
    data: &[u8],
    width: usize,
    height: usize,
    is_bgra: bool,
) -> Result<Vec<u8>, String> {
    if width == 0 || height == 0 {
        return Err("Frame dimensions must be positive".to_string());
    }
    let channels = if is_bgra { 4usize } else { 3usize };
    let expected_len = width
        .checked_mul(height)
        .and_then(|px| px.checked_mul(channels))
        .ok_or_else(|| "Frame dimensions overflow buffer size".to_string())?;
    if data.len() != expected_len {
        return Err(format!(
            "Expected {} bytes for {}x{} ({} ch), got {}",
            expected_len,
            width,
            height,
            channels,
            data.len()
        ));
    }

    let mut grid = vec![0u8; GRID_SIZE];
    let stride = width * channels;

    for cy in 0..GRID_HEIGHT {
        let y0 = (cy * height) / GRID_HEIGHT;
        let y1 = (((cy + 1) * height) / GRID_HEIGHT).max(y0 + 1).min(height);

        for cx in 0..GRID_WIDTH {
            let x0 = (cx * width) / GRID_WIDTH;
            let x1 = (((cx + 1) * width) / GRID_WIDTH).max(x0 + 1).min(width);

            let mut sum: u64 = 0;
            let mut count: u64 = 0;

            for y in y0..y1 {
                let row_offset = y * stride;
                for x in x0..x1 {
                    let idx = row_offset + x * channels;
                    let (r, g, b) = if is_bgra {
                        (data[idx + 2] as u64, data[idx + 1] as u64, data[idx] as u64)
                    } else {
                        (data[idx] as u64, data[idx + 1] as u64, data[idx + 2] as u64)
                    };
                    let luma = (77 * r + 150 * g + 29 * b) >> 8;
                    sum += luma;
                    count += 1;
                }
            }

            grid[cy * GRID_WIDTH + cx] = if count > 0 { (sum / count) as u8 } else { 0 };
        }
    }

    Ok(grid)
}

/// Compare two 64x36 grayscale grids with optional normalized exclusion masks.
pub fn diff_grayscale_grids(
    prev: &[u8],
    curr: &[u8],
    masks: &[RegionMask],
    cell_threshold: u8,
) -> Result<FrameDiffResult, String> {
    if prev.len() != GRID_SIZE || curr.len() != GRID_SIZE {
        return Err(format!(
            "Expected grayscale grids of length {}, got {} and {}",
            GRID_SIZE,
            prev.len(),
            curr.len()
        ));
    }

    let mut total_active_cells: usize = 0;
    let mut changed_cells: usize = 0;
    let mut min_cx: usize = GRID_WIDTH;
    let mut min_cy: usize = GRID_HEIGHT;
    let mut max_cx: usize = 0;
    let mut max_cy: usize = 0;

    for cy in 0..GRID_HEIGHT {
        let ny = (cy as f32 + 0.5) / GRID_HEIGHT as f32;
        let row = cy * GRID_WIDTH;
        for cx in 0..GRID_WIDTH {
            let nx = (cx as f32 + 0.5) / GRID_WIDTH as f32;
            if masks.iter().any(|m| m.contains(nx, ny)) {
                continue;
            }
            total_active_cells += 1;
            let idx = row + cx;
            let delta = prev[idx].abs_diff(curr[idx]);
            if delta >= cell_threshold {
                changed_cells += 1;
                if cx < min_cx {
                    min_cx = cx;
                }
                if cy < min_cy {
                    min_cy = cy;
                }
                if cx > max_cx {
                    max_cx = cx;
                }
                if cy > max_cy {
                    max_cy = cy;
                }
            }
        }
    }

    let change_ratio = if total_active_cells == 0 {
        0.0
    } else {
        changed_cells as f32 / total_active_cells as f32
    };

    let changed_rect = if changed_cells == 0 {
        None
    } else {
        Some((
            min_cx as f32 / GRID_WIDTH as f32,
            min_cy as f32 / GRID_HEIGHT as f32,
            (max_cx - min_cx + 1) as f32 / GRID_WIDTH as f32,
            (max_cy - min_cy + 1) as f32 / GRID_HEIGHT as f32,
        ))
    };

    Ok(FrameDiffResult {
        change_ratio,
        changed_rect,
        changed_cells,
        total_active_cells,
    })
}

/// Convenience helper: compute grids for two raw frames and diff them.
pub fn diff_frames(
    prev_data: &[u8],
    curr_data: &[u8],
    width: usize,
    height: usize,
    is_bgra: bool,
    masks: &[RegionMask],
    cell_threshold: u8,
) -> Result<FrameDiffResult, String> {
    let prev_grid = compute_grayscale_grid(prev_data, width, height, is_bgra)?;
    let curr_grid = compute_grayscale_grid(curr_data, width, height, is_bgra)?;
    diff_grayscale_grids(&prev_grid, &curr_grid, masks, cell_threshold)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_solid_rgb(width: usize, height: usize, r: u8, g: u8, b: u8) -> Vec<u8> {
        let mut buf = Vec::with_capacity(width * height * 3);
        for _ in 0..(width * height) {
            buf.push(r);
            buf.push(g);
            buf.push(b);
        }
        buf
    }

    fn make_solid_bgra(width: usize, height: usize, r: u8, g: u8, b: u8) -> Vec<u8> {
        let mut buf = Vec::with_capacity(width * height * 4);
        for _ in 0..(width * height) {
            buf.push(b);
            buf.push(g);
            buf.push(r);
            buf.push(255);
        }
        buf
    }

    #[test]
    fn identical_frames_have_zero_change() {
        let a = make_solid_rgb(128, 72, 40, 80, 120);
        let b = a.clone();
        let res = diff_frames(&a, &b, 128, 72, false, &[], 12).unwrap();
        assert_eq!(res.change_ratio, 0.0);
        assert_eq!(res.changed_rect, None);
        assert_eq!(res.changed_cells, 0);
        assert_eq!(res.total_active_cells, GRID_SIZE);
    }

    #[test]
    fn bgra_and_rgb_produce_identical_grids() {
        let rgb = make_solid_rgb(128, 72, 200, 100, 50);
        let bgra = make_solid_bgra(128, 72, 200, 100, 50);
        let g_rgb = compute_grayscale_grid(&rgb, 128, 72, false).unwrap();
        let g_bgra = compute_grayscale_grid(&bgra, 128, 72, true).unwrap();
        assert_eq!(g_rgb, g_bgra);
    }

    #[test]
    fn region_mask_ignores_status_bar_changes() {
        let width = 128;
        let height = 72;
        let prev = make_solid_rgb(width, height, 20, 20, 20);
        let mut curr = prev.clone();

        // Mutate only the top 2 rows (first grid row: y in [0, 1/36))
        for y in 0..2 {
            for x in 0..width {
                let idx = (y * width + x) * 3;
                curr[idx] = 250;
                curr[idx + 1] = 250;
                curr[idx + 2] = 250;
            }
        }

        // Without mask, change is detected in top row
        let unmasked = diff_frames(&prev, &curr, width, height, false, &[], 12).unwrap();
        assert_eq!(unmasked.changed_cells, GRID_WIDTH);
        assert!(unmasked.change_ratio > 0.0);
        let rect = unmasked.changed_rect.unwrap();
        assert_eq!(rect.0, 0.0);
        assert_eq!(rect.1, 0.0);
        assert!((rect.2 - 1.0).abs() < 1e-5);

        // With top status-bar mask covering [0.0, 0.05], change is ignored
        let mask = RegionMask::new(0.0, 0.0, 1.0, 0.05);
        let masked = diff_frames(&prev, &curr, width, height, false, &[mask], 12).unwrap();
        assert_eq!(masked.changed_cells, 0);
        assert_eq!(masked.change_ratio, 0.0);
        assert_eq!(masked.changed_rect, None);
        assert!(masked.total_active_cells < GRID_SIZE);
    }

    #[test]
    fn changed_rect_bounds_localized_change() {
        let width = 64;
        let height = 36;
        let prev = make_solid_rgb(width, height, 0, 0, 0);
        let mut curr = prev.clone();
        // Change cells x in [16..32), y in [9..18)
        for y in 9..18 {
            for x in 16..32 {
                let idx = (y * width + x) * 3;
                curr[idx] = 200;
                curr[idx + 1] = 200;
                curr[idx + 2] = 200;
            }
        }

        let res = diff_frames(&prev, &curr, width, height, false, &[], 12).unwrap();
        assert_eq!(res.changed_cells, 16 * 9);
        let rect = res.changed_rect.unwrap();
        assert!((rect.0 - 0.25).abs() < 1e-5);
        assert!((rect.1 - 0.25).abs() < 1e-5);
        assert!((rect.2 - 0.25).abs() < 1e-5);
        assert!((rect.3 - 0.25).abs() < 1e-5);
    }
}
