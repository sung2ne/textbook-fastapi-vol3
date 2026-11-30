import { initializeApp } from 'https://www.gstatic.com/firebasejs/10.7.0/firebase-app.js';
import { getMessaging, getToken, onMessage } from 'https://www.gstatic.com/firebasejs/10.7.0/firebase-messaging.js';

const firebaseConfig = {
    apiKey: "YOUR_API_KEY",
    authDomain: "YOUR_PROJECT.firebaseapp.com",
    projectId: "YOUR_PROJECT",
    storageBucket: "YOUR_PROJECT.appspot.com",
    messagingSenderId: "YOUR_SENDER_ID",
    appId: "YOUR_APP_ID"
};

const app = initializeApp(firebaseConfig);
const messaging = getMessaging(app);

// FCM 토큰 발급 및 서버 등록 (버튼을 눌렀을 때 실행)
async function initFCM() {
    try {
        // 알림 권한 요청
        const permission = await Notification.requestPermission();
        if (permission !== 'granted') {
            console.log('알림 권한 거부됨');
            return;
        }

        // FCM 토큰 발급 (서비스 워커는 /firebase-messaging-sw.js를 자동으로 등록한다)
        const token = await getToken(messaging, {
            vapidKey: 'YOUR_VAPID_KEY'
        });

        // 서버에 토큰 등록 (로그인 쿠키가 함께 간다)
        await fetch('/api/notifications/devices/register', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ fcm_token: token })
        });

    } catch (error) {
        console.error('FCM 초기화 실패:', error);
    }
}

// 포그라운드(탭이 열려 있을 때) 메시지 수신
onMessage(messaging, (payload) => {
    // 탭이 열려 있으면 WebSocket 알림이 이미 화면에 보이므로 알림 창을 또 띄우지 않는다
    console.log('포그라운드 메시지:', payload.data);
});

// 사용자가 버튼을 눌렀을 때 시작
document.getElementById('enable-push')?.addEventListener('click', initFCM);
