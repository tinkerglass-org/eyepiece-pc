use crate::{Capture, CpuFormat, CpuImage, Frame, FrameData};
use ::screencapturekit::cg::CGRect;
use ::screencapturekit::cm::{CMSampleBufferExt, CMSampleBufferSCExt, SCFrameStatus};
pub use ::screencapturekit::cv::CVPixelBuffer;
use ::screencapturekit::cv::CVPixelBufferLockFlags;
use ::screencapturekit::prelude::*;
use ::screencapturekit::screenshot_manager::{CGImageExt, SCScreenshotManager};
use ::screencapturekit::stream::configuration::color_matrix;
use ::screencapturekit::stream::delegate_trait::ErrorHandler;
use eyepiece_link::clock::mono_us;
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

#[derive(Default)]
struct State {
    latest: Option<(CMSampleBuffer, u64)>,
    error: Option<String>,
}

#[derive(Default)]
struct Shared {
    state: Mutex<State>,
    changed: Condvar,
}

struct Handler(Arc<Shared>);

impl SCStreamOutputTrait for Handler {
    fn did_output_sample_buffer(&self, sample: CMSampleBuffer, kind: SCStreamOutputType) {
        if kind != SCStreamOutputType::Screen
            || sample.frame_status() != Some(SCFrameStatus::Complete)
            || sample.pixel_buffer().is_none()
        {
            return;
        }
        let arrived = mono_us();
        let mut state = self
            .0
            .state
            .lock()
            .unwrap_or_else(|error| error.into_inner());
        state.latest = Some((sample, arrived));
        self.0.changed.notify_one();
    }
}

pub struct ScreenCapture {
    stream: SCStream,
    shared: Arc<Shared>,
    last: Option<CMSampleBuffer>,
    description: String,
    native: bool,
    frame_interval_us: u64,
    last_frame_us: u64,
}

fn permission_error(error: impl std::fmt::Display) -> String {
    format!("ScreenCaptureKit: {error}. Allow Screen Recording for your terminal or app in System Settings > Privacy & Security, then restart it.")
}

/// What a capture follows: a whole display or one window.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Target {
    /// A display by ID; `None` is the first available display.
    Display(Option<u32>),
    /// A window by its window ID, followed wherever it is, also behind other windows.
    Window(u32),
}

/// A display or window that can be captured. Sizes are in points.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TargetInfo {
    pub window: bool,
    pub id: u32,
    pub title: String,
    pub application: String,
    pub width: u32,
    pub height: u32,
    pub on_screen: bool,
}

/// A still picture of a target: tightly packed RGBA rows.
pub struct Thumbnail {
    pub width: u32,
    pub height: u32,
    pub rgba: Vec<u8>,
}

const MIN_WINDOW_POINTS: f64 = 64.0;

fn shareable_content() -> Result<SCShareableContent, String> {
    SCShareableContent::create()
        .with_exclude_desktop_windows(true)
        .with_on_screen_windows_only(false)
        .get()
        .map_err(permission_error)
}

/// Application windows a person would pick: normal layer, titled, not tiny, not our own.
fn window_info(window: &SCWindow) -> Option<TargetInfo> {
    if window.window_layer() != 0 {
        return None;
    }
    let frame = window.frame();
    if frame.size.width < MIN_WINDOW_POINTS || frame.size.height < MIN_WINDOW_POINTS {
        return None;
    }
    let title = window.title().unwrap_or_default().trim().to_owned();
    let application = window.owning_application()?;
    if title.is_empty() || u32::try_from(application.process_id()).is_ok_and(|pid| pid == std::process::id()) {
        return None;
    }
    Some(TargetInfo {
        window: true,
        id: window.window_id(),
        title,
        application: application.application_name(),
        width: frame.size.width as u32,
        height: frame.size.height as u32,
        on_screen: window.is_on_screen(),
    })
}

/// The displays, then the windows: on-screen windows first, each group by application and title.
pub fn targets() -> Result<Vec<TargetInfo>, String> {
    let content = shareable_content()?;
    let mut targets: Vec<TargetInfo> = content
        .displays()
        .iter()
        .map(|display| TargetInfo {
            window: false,
            id: display.display_id(),
            title: String::new(),
            application: String::new(),
            width: display.width(),
            height: display.height(),
            on_screen: true,
        })
        .collect();
    let mut windows: Vec<TargetInfo> = content.windows().iter().filter_map(window_info).collect();
    windows.sort_by(|a, b| {
        (!a.on_screen, a.application.to_lowercase(), a.title.to_lowercase(), a.id)
            .cmp(&(!b.on_screen, b.application.to_lowercase(), b.title.to_lowercase(), b.id))
    });
    targets.append(&mut windows);
    Ok(targets)
}

pub fn list() -> Result<String, String> {
    let targets = targets()?;
    let mut output = String::from("ScreenCaptureKit displays (--display-id ID):\n");
    for display in targets.iter().filter(|target| !target.window) {
        output.push_str(&format!("  {}: {}x{}\n", display.id, display.width, display.height));
    }
    output.push_str("ScreenCaptureKit windows (--window-id ID):\n");
    for window in targets.iter().filter(|target| target.window) {
        output.push_str(&format!(
            "  {}: {}x{} {} - {}{}\n",
            window.id,
            window.width,
            window.height,
            window.application,
            window.title,
            if window.on_screen { "" } else { " (not on screen)" }
        ));
    }
    Ok(output)
}

#[link(name = "CoreGraphics", kind = "framework")]
unsafe extern "C" {
    fn CGMainDisplayID() -> u32;
}

/// Connects this process to the window server. A command-line process has no connection until
/// something asks for one, and creating a window filter asserts (`CGS_REQUIRE_INIT`) without it.
fn connect_window_server() {
    static CONNECTED: std::sync::Once = std::sync::Once::new();
    CONNECTED.call_once(|| {
        unsafe { CGMainDisplayID() };
    });
}

struct Resolved {
    filter: SCContentFilter,
    /// capture size in pixels
    width: u32,
    height: u32,
    label: String,
}

fn resolve(target: Target) -> Result<Resolved, String> {
    let content = shareable_content()?;
    match target {
        Target::Display(display_id) => {
            let display = content
                .displays()
                .into_iter()
                .find(|display| display_id.is_none_or(|id| display.display_id() == id))
                .ok_or("No matching display; run --list to see available display IDs")?;
            let filter = SCContentFilter::create()
                .with_display(&display)
                .with_excluding_windows(&[])
                .build()
                .map_err(permission_error)?;
            Ok(Resolved {
                filter,
                width: display.width(),
                height: display.height(),
                label: format!("display {}", display.display_id()),
            })
        }
        Target::Window(window_id) => {
            let window = content
                .windows()
                .into_iter()
                .find(|window| window.window_id() == window_id)
                .ok_or("The chosen window no longer exists (window IDs change when an app restarts); choose a window again or run --list")?;
            connect_window_server();
            let filter = SCContentFilter::create().with_window(&window).build().map_err(permission_error)?;
            let frame = window.frame();
            let (width, height) = window_pixels(frame.size.width, frame.size.height, filter.point_pixel_scale())?;
            let application = window.owning_application().map(|app| app.application_name()).unwrap_or_default();
            Ok(Resolved {
                filter,
                width,
                height,
                label: format!("window {window_id} ({application}: {})", window.title().unwrap_or_default()),
            })
        }
    }
}

/// A window's capture size: its point size at the display's pixel scale, even in both directions.
fn window_pixels(width: f64, height: f64, scale: f32) -> Result<(u32, u32), String> {
    let scale = if scale.is_finite() && scale >= 1.0 { f64::from(scale) } else { 1.0 };
    let pixels = |points: f64| ((points * scale).round().clamp(0.0, 16384.0) as u32) & !1;
    let (width, height) = (pixels(width), pixels(height));
    if width < 2 || height < 2 {
        return Err("The chosen window has no visible area (is it minimized?)".into());
    }
    Ok((width, height))
}

/// The largest size with the source's aspect ratio inside `limit`, never enlarging.
fn fit_size(source: (u32, u32), limit: (u32, u32)) -> (u32, u32) {
    let scale = (f64::from(limit.0) / f64::from(source.0))
        .min(f64::from(limit.1) / f64::from(source.1))
        .min(1.0);
    let side = |value: u32| ((f64::from(value) * scale).round() as u32).max(1);
    (side(source.0), side(source.1))
}

/// One still frame of a display or window, at most `limit` pixels in each direction. Needs macOS 14.
pub fn thumbnail(target: Target, limit: (u32, u32)) -> Result<Thumbnail, String> {
    if limit.0 == 0 || limit.1 == 0 {
        return Err("thumbnail size must not be zero".into());
    }
    let resolved = resolve(target)?;
    let (width, height) = fit_size((resolved.width, resolved.height), limit);
    let configuration = SCStreamConfiguration::new()
        .with_width(width)
        .with_height(height)
        .with_scales_to_fit(true)
        .with_shows_cursor(false);
    let image = SCScreenshotManager::capture_image(&resolved.filter, &configuration)
        .map_err(|error| format!("ScreenCaptureKit preview of {}: {error}", resolved.label))?;
    let (width, height) = (image.width(), image.height());
    let rgba = image.rgba_data().map_err(|error| format!("ScreenCaptureKit preview: {error}"))?;
    if width == 0 || height == 0 || rgba.len() != width * height * 4 {
        return Err("ScreenCaptureKit returned an invalid preview image".into());
    }
    Ok(Thumbnail {
        width: u32::try_from(width).map_err(|_| "preview width overflow")?,
        height: u32::try_from(height).map_err(|_| "preview height overflow")?,
        rgba,
    })
}

impl ScreenCapture {
    pub fn open(target: Target, fps: u32, cursor: bool) -> Result<Self, String> {
        Self::open_config(target, fps, cursor, None)
    }

    pub fn open_native(
        target: Target,
        fps: u32,
        cursor: bool,
        output: (u32, u32),
        letterbox: bool,
    ) -> Result<Self, String> {
        Self::open_config(target, fps, cursor, Some((output, letterbox)))
    }

    fn open_config(
        target: Target,
        fps: u32,
        cursor: bool,
        output: Option<((u32, u32), bool)>,
    ) -> Result<Self, String> {
        if fps == 0 || fps > i32::MAX as u32 {
            return Err("ScreenCaptureKit needs a positive frame rate below 2^31".into());
        }
        let Resolved { filter, width, height, label } = resolve(target)?;
        let mut configuration = SCStreamConfiguration::new()
            .with_width(width)
            .with_height(height)
            .with_pixel_format(PixelFormat::BGRA)
            .with_shows_cursor(cursor)
            .with_queue_depth(3)
            .with_minimum_frame_interval(&CMTime::new(1, fps as i32));
        if let Some((output, letterbox)) = output {
            let rect = crate::layout::fit_rect((width, height), output, letterbox)?;
            configuration = configuration
                .with_width(output.0)
                .with_height(output.1)
                .with_pixel_format(PixelFormat::YCbCr_420v)
                .with_scales_to_fit(true)
                .with_destination_rect(CGRect::new(
                    f64::from(rect.x),
                    f64::from(rect.y),
                    f64::from(rect.width),
                    f64::from(rect.height),
                ))
                .with_background_color(0.0, 0.0, 0.0)
                .with_color_space_name("kCGColorSpaceITUR_709")
                .map_err(|error| error.to_string())?
                .with_color_matrix(color_matrix::ITU_R_709_2)
                .map_err(|error| error.to_string())?;
        }
        let shared = Arc::new(Shared::default());
        let errors = shared.clone();
        let delegate = ErrorHandler::new(move |error| {
            let mut state = errors
                .state
                .lock()
                .unwrap_or_else(|error| error.into_inner());
            state.error = Some(format!("ScreenCaptureKit stopped: {error}"));
            errors.changed.notify_one();
        });
        let mut stream = SCStream::new_with_delegate(&filter, &configuration, delegate)
            .map_err(permission_error)?;
        stream
            .add_output_handler(Handler(shared.clone()), SCStreamOutputType::Screen)
            .map_err(permission_error)?;
        stream.start_capture().map_err(permission_error)?;
        Ok(Self {
            stream,
            shared,
            last: None,
            description: match output {
                Some((size, _)) => format!("ScreenCaptureKit {label}: {width}x{height} -> {}x{} NV12, up to {fps} fps (native surface; no CPU readback)", size.0, size.1),
                None => format!("ScreenCaptureKit {label}: {width}x{height} BGRA, up to {fps} fps (CPU copy)"),
            },
            native: output.is_some(),
            frame_interval_us: 1_000_000 / u64::from(fps),
            last_frame_us: 0,
        })
    }

    fn frame_from_sample(&self, sample: &CMSampleBuffer, t_us: u64) -> Result<Frame, String> {
        if !self.native {
            return Self::copy_sample(sample, t_us);
        }
        let pixels = sample
            .pixel_buffer()
            .ok_or("ScreenCaptureKit sample has no pixel buffer")?;
        if pixels.pixel_format() != u32::from_be_bytes(*b"420v")
            || pixels.width() == 0
            || pixels.height() == 0
        {
            return Err("ScreenCaptureKit did not deliver a video-range NV12 surface".into());
        }
        Ok(Frame {
            t_us,
            t_ready_us: mono_us(),
            data: FrameData::PixelBuffer(pixels),
        })
    }

    fn copy_sample(sample: &CMSampleBuffer, t_us: u64) -> Result<Frame, String> {
        let pixels = sample
            .pixel_buffer()
            .ok_or("ScreenCaptureKit sample has no pixel buffer")?;
        let width = pixels.width();
        let height = pixels.height();
        let stride = pixels.bytes_per_row();
        let length = stride
            .checked_mul(height)
            .ok_or("ScreenCaptureKit pixel buffer size overflow")?;
        if width == 0
            || height == 0
            || stride
                < width
                    .checked_mul(4)
                    .ok_or("ScreenCaptureKit row size overflow")?
        {
            return Err("ScreenCaptureKit returned an invalid BGRA layout".into());
        }
        let guard = pixels
            .lock(CVPixelBufferLockFlags::READ_ONLY)
            .map_err(|error| format!("ScreenCaptureKit pixel buffer lock failed: {error}"))?;
        let bytes = unsafe { guard.as_slice() }
            .ok_or("ScreenCaptureKit pixel buffer is not CPU-readable")?;
        let data = bytes
            .get(..length)
            .ok_or("ScreenCaptureKit pixel buffer is truncated")?
            .to_vec();
        Ok(Frame {
            t_us,
            t_ready_us: mono_us(),
            data: FrameData::Cpu(CpuImage {
                width: u32::try_from(width).map_err(|_| "ScreenCaptureKit width overflow")?,
                height: u32::try_from(height).map_err(|_| "ScreenCaptureKit height overflow")?,
                stride,
                format: CpuFormat::Bgrx,
                data,
            }),
        })
    }
}

impl Capture for ScreenCapture {
    fn next_frame(&mut self, force: bool) -> Result<Option<Frame>, String> {
        let state = self
            .shared
            .state
            .lock()
            .unwrap_or_else(|error| error.into_inner());
        let force_wait = if force && self.last.is_some() {
            Duration::from_micros(
                self.last_frame_us
                    .saturating_add(self.frame_interval_us)
                    .saturating_sub(mono_us()),
            )
        } else {
            Duration::from_millis(100)
        };
        let (mut state, _) = self
            .shared
            .changed
            .wait_timeout_while(state, force_wait, |state| {
                state.latest.is_none() && state.error.is_none()
            })
            .unwrap_or_else(|error| error.into_inner());
        if let Some(error) = &state.error {
            return Err(error.clone());
        }
        let latest = state.latest.take();
        drop(state);
        if let Some((sample, timestamp)) = latest {
            self.last = Some(sample.clone());
            self.last_frame_us = mono_us();
            return self.frame_from_sample(&sample, timestamp).map(Some);
        }
        if force {
            if let Some(sample) = &self.last {
                self.last_frame_us = mono_us();
                return self.frame_from_sample(sample, self.last_frame_us).map(Some);
            }
        }
        Ok(None)
    }

    fn describe(&self) -> String {
        self.description.clone()
    }

    fn refresh_hz(&self) -> Option<f64> {
        None
    }
}

impl Drop for ScreenCapture {
    fn drop(&mut self) {
        let _ = self.stream.stop_capture();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn window_capture_size_follows_the_pixel_scale_and_stays_even() {
        assert_eq!(window_pixels(800.0, 600.0, 2.0), Ok((1600, 1200)));
        assert_eq!(window_pixels(801.0, 601.0, 1.0), Ok((800, 600)));
        assert_eq!(window_pixels(640.5, 480.0, f32::NAN), Ok((640, 480)));
        assert!(window_pixels(0.0, 480.0, 2.0).is_err());
    }

    #[test]
    fn thumbnails_keep_the_aspect_ratio_and_never_enlarge() {
        assert_eq!(fit_size((3840, 2160), (480, 300)), (480, 270));
        assert_eq!(fit_size((600, 1600), (480, 300)), (113, 300));
        assert_eq!(fit_size((200, 100), (480, 300)), (200, 100));
        assert_eq!(fit_size((10000, 1), (480, 300)), (480, 1));
    }
}
