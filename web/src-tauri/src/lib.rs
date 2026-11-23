use tauri::{
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Manager, WindowEvent,
};

fn show_main_window(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

#[cfg(target_os = "windows")]
fn apply_native_dark_titlebar(window: &tauri::WebviewWindow) {
    use std::{ffi::c_void, mem::size_of};
    use windows::Win32::Graphics::Dwm::{DwmSetWindowAttribute, DWMWINDOWATTRIBUTE};

    let _ = window.set_theme(Some(tauri::Theme::Dark));

    if let Ok(hwnd) = window.hwnd() {
        let black = 0_u32;
        let soft_white = 0x00F2_F2F2_u32;

        unsafe {
            let caption = DwmSetWindowAttribute(
                hwnd,
                DWMWINDOWATTRIBUTE(35),
                (&black as *const u32).cast::<c_void>(),
                size_of::<u32>() as u32,
            );
            let text = DwmSetWindowAttribute(
                hwnd,
                DWMWINDOWATTRIBUTE(36),
                (&soft_white as *const u32).cast::<c_void>(),
                size_of::<u32>() as u32,
            );
            let border = DwmSetWindowAttribute(
                hwnd,
                DWMWINDOWATTRIBUTE(34),
                (&black as *const u32).cast::<c_void>(),
                size_of::<u32>() as u32,
            );

            let _ = (caption, text, border);
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_notification::init())
        .setup(|app| {
            if let Some(window) = app.get_webview_window("main") {
                #[cfg(target_os = "windows")]
                apply_native_dark_titlebar(&window);
            }

            let open = MenuItem::with_id(app, "open", "Open DaevAI", true, None::<&str>)?;
            let separator = PredefinedMenuItem::separator(app)?;
            let quit = MenuItem::with_id(app, "quit", "Quit DaevAI", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &separator, &quit])?;

            let tray = TrayIconBuilder::new()
                .icon(app.default_window_icon().expect("app icon configured").clone())
                .tooltip("DaevAI · Trading workstation")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => show_main_window(app),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main_window(tray.app_handle());
                    }
                })
                .build(app)?;

            app.manage(tray);
            Ok(())
        })
        .on_window_event(|window, event| {
            match event {
                WindowEvent::CloseRequested { api, .. } => {
                    api.prevent_close();
                    let _ = window.hide();
                }
                WindowEvent::Resized(_) => {
                    let fullscreen = window.is_fullscreen().unwrap_or(false);
                    let maximized = window.is_maximized().unwrap_or(false);
                    let show_titlebar = !fullscreen && !maximized;

                    if window.is_decorated().unwrap_or(true) != show_titlebar {
                        let _ = window.set_decorations(show_titlebar);
                    }
                }
                _ => {}
            }
        })
        .run(tauri::generate_context!())
        .expect("DaevAI desktop runtime failed");
}
