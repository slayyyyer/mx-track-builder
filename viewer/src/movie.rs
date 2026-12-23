//! Writes an MP4 with the video maker that comes with Windows, on the graphics card where it can.
use std::path::{Path, PathBuf};

use windows::core::{w, HSTRING, PCWSTR};
use windows::Win32::Media::MediaFoundation::*;
use windows::Win32::System::Com::{CoInitializeEx, CoTaskMemFree, COINIT_MULTITHREADED};
use windows::Win32::System::LibraryLoader::LoadLibraryW;
use windows::Win32::UI::Shell::{FOLDERID_Pictures, FOLDERID_Videos, SHGetKnownFolderPath, KF_FLAG_DEFAULT};

use crate::track::Res;

pub const RATE: u32 = 60; // pictures a second

pub struct Movie {
    to: IMFSinkWriter,
    stream: u32,
    w: u32,
    h: u32,
    n: i64,
}

fn said(e: windows::core::Error) -> String {
    format!("Windows could not make the video: {}", e.message())
}

impl Movie {
    /// `path` ends in .mp4. Its width and height are even.
    pub fn new(path: &Path, w: u32, h: u32) -> Res<Movie> {
        unsafe {
            for lib in [w!("mfplat.dll"), w!("mfreadwrite.dll")] {
                LoadLibraryW(lib).map_err(|_| "this Windows has no video maker; its Media Feature Pack adds one")?;
            }
            _ = CoInitializeEx(None, COINIT_MULTITHREADED);
            MFStartup(MF_VERSION, MFSTARTUP_FULL).map_err(said)?;
            // some graphics cards' own video makers refuse some sizes: then the slower one
            Movie::open(path, w, h, true).or_else(|_| Movie::open(path, w, h, false)).map_err(said)
        }
    }

    unsafe fn open(path: &Path, w: u32, h: u32, card: bool) -> windows::core::Result<Movie> {
        let mut how = None;
        MFCreateAttributes(&mut how, 1)?;
        let how = how.unwrap();
        how.SetUINT32(&MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, card as u32)?;
        let to = MFCreateSinkWriterFromURL(&HSTRING::from(path.as_os_str()), None, &how)?;
        let kind = |sub| -> windows::core::Result<IMFMediaType> {
            let t = MFCreateMediaType()?;
            t.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Video)?;
            t.SetGUID(&MF_MT_SUBTYPE, sub)?;
            t.SetUINT32(&MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive.0 as u32)?;
            t.SetUINT64(&MF_MT_FRAME_SIZE, (w as u64) << 32 | h as u64)?;
            t.SetUINT64(&MF_MT_FRAME_RATE, (RATE as u64) << 32 | 1)?;
            t.SetUINT64(&MF_MT_PIXEL_ASPECT_RATIO, 1 << 32 | 1)?;
            t.SetUINT32(&MF_MT_VIDEO_PRIMARIES, MFVideoPrimaries_BT709.0 as u32)?;
            t.SetUINT32(&MF_MT_TRANSFER_FUNCTION, MFVideoTransFunc_709.0 as u32)?;
            t.SetUINT32(&MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT709.0 as u32)?;
            t.SetUINT32(&MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235.0 as u32)?;
            Ok(t)
        };
        let out = kind(&MFVideoFormat_H264)?;
        out.SetUINT32(&MF_MT_AVG_BITRATE, (w as u64 * h as u64 * RATE as u64 * 13 / 100) as u32)?; // 16 Mbit/s at 1080p
        out.SetUINT32(&MF_MT_MPEG2_PROFILE, eAVEncH264VProfile_High.0 as u32)?;
        let stream = to.AddStream(&out)?;
        let from = kind(&MFVideoFormat_NV12)?;
        from.SetUINT32(&MF_MT_DEFAULT_STRIDE, w)?;
        to.SetInputMediaType(stream, &from, None)?;
        to.BeginWriting()?;
        Ok(Movie { to, stream, w, h, n: 0 })
    }

    /// The next picture: `h` rows of brightness and `h / 2` of colour, each `row` bytes from the last.
    pub fn add(&mut self, data: &[u8], row: usize) -> Res<()> {
        let (w, rows) = (self.w as usize, (self.h * 3 / 2) as usize);
        unsafe {
            let all = (w * rows) as u32;
            let put = || -> windows::core::Result<()> {
                let b = MFCreateMemoryBuffer(all)?;
                let mut p = std::ptr::null_mut();
                b.Lock(&mut p, None, None)?;
                let into = std::slice::from_raw_parts_mut(p, w * rows);
                for (to, from) in into.chunks_exact_mut(w).zip(data.chunks(row)) {
                    to.copy_from_slice(&from[..w]);
                }
                b.Unlock()?;
                b.SetCurrentLength(all)?;
                let s = MFCreateSample()?;
                s.AddBuffer(&b)?;
                let at = |n: i64| n * 10_000_000 / RATE as i64;
                s.SetSampleTime(at(self.n))?;
                s.SetSampleDuration(at(self.n + 1) - at(self.n))?;
                self.to.WriteSample(self.stream, &s)
            };
            put().map_err(said)?;
        }
        self.n += 1;
        Ok(())
    }

    pub fn finish(self) -> Res<()> {
        unsafe { self.to.Finalize().map_err(said) }
    }
}

/// What a video is called until it is whole.
pub fn part(path: &Path) -> PathBuf {
    path.with_extension("part.mp4")
}

/// The folder Windows keeps your pictures or videos in, wherever that has been moved to.
fn home(video: bool) -> Res<PathBuf> {
    unsafe {
        let p = SHGetKnownFolderPath(if video { &FOLDERID_Videos } else { &FOLDERID_Pictures }, KF_FLAG_DEFAULT, None).map_err(|e| e.message())?;
        let s = p.to_string();
        CoTaskMemFree(Some(PCWSTR(p.0).0 as _));
        Ok(s.map_err(|e| e.to_string())?.into())
    }
}

/// A name nothing has yet, in the folder Windows keeps your pictures or videos in, or in `inside`.
pub fn place(inside: Option<&Path>, video: bool, track: &str) -> Res<PathBuf> {
    let folder = match inside {
        Some(f) => f.to_path_buf(),
        None => home(video)?.join("MX Track Viewer"),
    };
    std::fs::create_dir_all(&folder).map_err(|e| format!("{}: {e}", folder.display()))?;
    let end = if video { "mp4" } else { "png" };
    Ok((1..).map(|n| folder.join(format!("{track} {n}.{end}"))).find(|p| !p.exists() && !part(p).exists()).unwrap())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nothing_is_written_over() {
        let dir = std::env::temp_dir().join(format!("mxs-view-test-{}", std::process::id()));
        let name = |video| place(Some(&dir), video, "Test").unwrap().file_name().unwrap().to_string_lossy().into_owned();
        assert_eq!((name(false), name(true)), ("Test 1.png".into(), "Test 1.mp4".into()));
        std::fs::write(dir.join("Test 1.png"), "").unwrap();
        std::fs::write(dir.join("Test 1.part.mp4"), "").unwrap(); // one being made
        assert_eq!((name(false), name(true)), ("Test 2.png".into(), "Test 2.mp4".into()));
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn windows_says_where_your_pictures_and_videos_are() {
        let (a, b) = (home(false).unwrap(), home(true).unwrap());
        assert!(a.is_absolute() && b.is_absolute() && a != b);
    }
}
