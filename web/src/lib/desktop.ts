export interface DesktopNotice {
    title: string;
    body: string;
}

export const isDesktopApp = (): boolean =>
    typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

/** Send a native OS notification when running inside Tauri; browsers remain unaffected. */
export async function sendDesktopNotification({ title, body }: DesktopNotice): Promise<boolean> {
    const notifications = window.__TAURI__?.notification;
    if (!isDesktopApp() || !notifications) return false;

    try {
        let permitted = await notifications.isPermissionGranted();
        if (!permitted) permitted = (await notifications.requestPermission()) === "granted";
        if (!permitted) return false;

        notifications.sendNotification({ title, body });
        return true;
    } catch {
        return false;
    }
}
