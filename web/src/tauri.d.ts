interface DesktopNotificationApi {
    isPermissionGranted(): Promise<boolean>;
    requestPermission(): Promise<string>;
    sendNotification(options: { title: string; body: string }): void;
}

interface Window {
    __TAURI_INTERNALS__?: unknown;
    __TAURI__?: {
        notification?: DesktopNotificationApi;
    };
}
