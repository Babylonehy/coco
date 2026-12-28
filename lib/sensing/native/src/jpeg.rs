//! Fast BGRA/RGB to JPEG encoding in pure Rust.

use jpeg_encoder::{ColorType, Encoder};

/// Encode raw RGB or BGRA bytes into a JPEG byte vector.
pub fn encode_jpeg(
    data: &[u8],
    width: u16,
    height: u16,
    is_bgra: bool,
    quality: u8,
) -> Result<Vec<u8>, String> {
    if width == 0 || height == 0 {
        return Err("Image dimensions must be positive".to_string());
    }
    let q = quality.clamp(1, 100);
    let channels = if is_bgra { 4usize } else { 3usize };
    let expected_len = (width as usize)
        .checked_mul(height as usize)
        .and_then(|px| px.checked_mul(channels))
        .ok_or_else(|| "Image dimensions overflow buffer size".to_string())?;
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

    let mut output = Vec::with_capacity((width as usize * height as usize) / 4);
    let encoder = Encoder::new(&mut output, q);

    if is_bgra {
        let mut rgb = Vec::with_capacity(width as usize * height as usize * 3);
        for chunk in data.chunks_exact(4) {
            rgb.push(chunk[2]);
            rgb.push(chunk[1]);
            rgb.push(chunk[0]);
        }
        encoder
            .encode(&rgb, width, height, ColorType::Rgb)
            .map_err(|e| format!("JPEG encode failed: {e}"))?;
    } else {
        encoder
            .encode(data, width, height, ColorType::Rgb)
            .map_err(|e| format!("JPEG encode failed: {e}"))?;
    }

    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn encodes_valid_jpeg_from_rgb() {
        let rgb = vec![120u8; 64 * 36 * 3];
        let jpeg = encode_jpeg(&rgb, 64, 36, false, 70).unwrap();
        assert!(jpeg.len() > 20);
        // JPEG SOI (FFD8) and EOI (FFD9)
        assert_eq!(&jpeg[..2], &[0xFF, 0xD8]);
        assert_eq!(&jpeg[jpeg.len() - 2..], &[0xFF, 0xD9]);
    }

    #[test]
    fn encodes_valid_jpeg_from_bgra() {
        let mut bgra = Vec::with_capacity(64 * 36 * 4);
        for _ in 0..(64 * 36) {
            bgra.extend_from_slice(&[50, 100, 200, 255]);
        }
        let jpeg = encode_jpeg(&bgra, 64, 36, true, 75).unwrap();
        assert!(jpeg.len() > 20);
        assert_eq!(&jpeg[..2], &[0xFF, 0xD8]);
        assert_eq!(&jpeg[jpeg.len() - 2..], &[0xFF, 0xD9]);
    }

    #[test]
    fn rejects_mismatched_buffer_length() {
        let err = encode_jpeg(&[0u8; 10], 10, 10, false, 70).unwrap_err();
        assert!(err.contains("Expected 300 bytes"));
    }
}
