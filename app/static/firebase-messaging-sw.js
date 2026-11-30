// Firebase SDK
importScripts('https://www.gstatic.com/firebasejs/10.7.0/firebase-app-compat.js');
importScripts('https://www.gstatic.com/firebasejs/10.7.0/firebase-messaging-compat.js');

firebase.initializeApp({
    apiKey: "YOUR_API_KEY",
    authDomain: "YOUR_PROJECT.firebaseapp.com",
    projectId: "YOUR_PROJECT",
    storageBucket: "YOUR_PROJECT.appspot.com",
    messagingSenderId: "YOUR_SENDER_ID",
    appId: "YOUR_APP_ID"
});

const messaging = firebase.messaging();

// 백그라운드 메시지 수신: 서버가 data 메시지로 보내므로 알림 창은 여기서만 만든다
messaging.onBackgroundMessage((payload) => {
    const { title, body, link } = payload.data;

    self.registration.showNotification(title, {
        body: body,
        icon: '/static/icons/notification-icon.png',
        data: { link }
    });
});

// 알림 클릭 처리
self.addEventListener('notificationclick', (event) => {
    event.notification.close();

    const link = event.notification.data?.link;
    if (link && /^\/(?![\/\\\t\r\n])/.test(link)) {
        event.waitUntil(
            clients.openWindow(link)
        );
    }
});
