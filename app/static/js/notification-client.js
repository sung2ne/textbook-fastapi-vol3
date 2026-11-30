class NotificationClient {
    constructor() {
        this.ws = null;
        this.reconnectAttempts = 0;
        this.maxReconnectAttempts = 5;
        this.onNotification = null;
        this.pingInterval = null;
    }

    connect() {
        // 로그인 쿠키가 핸드셰이크 요청에 자동으로 실린다. 주소에 토큰을 넣지 않는다
        const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
        this.ws = new WebSocket(`${protocol}://${location.host}/ws/notifications`);

        this.ws.onopen = () => {
            console.log('알림 연결됨');
            this.reconnectAttempts = 0;
            this.startPing();
        };

        this.ws.onmessage = (event) => {
            const data = JSON.parse(event.data);
            this.handleMessage(data);
        };

        this.ws.onclose = (event) => {
            console.log('알림 연결 끊김');
            this.stopPing();
            // 로그인이 필요하거나(4401) 허용되지 않은 출처(4403)이면 다시 시도해도 같은 결과다
            if (event.code === 4401 || event.code === 4403) {
                return;
            }
            this.tryReconnect();
        };

        this.ws.onerror = (error) => {
            console.error('알림 오류:', error);
        };
    }

    handleMessage(data) {
        switch (data.type) {
            case 'connected':
                console.log(data.message);
                break;

            case 'notification':
                this.showNotification(data.data);
                if (this.onNotification) {
                    this.onNotification(data.data);
                }
                break;

            case 'pong':
                // Ping 응답
                break;
        }
    }

    showNotification(notification) {
        // 브라우저 알림
        if (window.Notification && Notification.permission === 'granted') {
            new Notification(notification.title, {
                body: notification.message,
                icon: '/static/icons/notification.png'
            });
        }

        // UI 업데이트
        this.updateBadge();
        this.addToList(notification);
    }

    updateBadge() {
        const badge = document.getElementById('notification-badge');
        if (badge) {
            const count = parseInt(badge.textContent || '0') + 1;
            badge.textContent = count;
            badge.style.display = 'block';
        }
    }

    addToList(notification) {
        const list = document.getElementById('notification-list');
        if (!list) return;

        // 알림 문구에는 다른 사용자가 쓴 글이 섞일 수 있으므로 innerHTML에 넣지 않고
        // textContent로 넣는다. 글이 HTML로 해석되지 않는다.
        const title = document.createElement('div');
        title.className = 'title';
        title.textContent = notification.title;

        const message = document.createElement('div');
        message.className = 'message';
        message.textContent = notification.message;

        const time = document.createElement('div');
        time.className = 'time';
        time.textContent = this.formatTime(notification.created_at);

        const item = document.createElement('div');
        item.className = 'notification-item unread';
        item.append(title, message, time);

        item.onclick = () => {
            this.markAsRead(notification.id);
            // 서버가 만든 사이트 안 주소만 따라간다 (/로 시작하되 //, /\, /탭/ 으로 시작하지 않는 것)
            if (notification.link && /^\/(?![\/\\\t\r\n])/.test(notification.link)) {
                window.location.href = notification.link;
            }
        };
        list.prepend(item);
    }

    markAsRead(notificationId) {
        this.ws.send(JSON.stringify({
            type: 'mark_read',
            notification_id: notificationId
        }));
    }

    // Ping으로 연결 유지
    startPing() {
        this.pingInterval = setInterval(() => {
            if (this.ws.readyState === WebSocket.OPEN) {
                this.ws.send(JSON.stringify({ type: 'ping' }));
            }
        }, 30000);  // 30초마다
    }

    stopPing() {
        if (this.pingInterval) {
            clearInterval(this.pingInterval);
            this.pingInterval = null;
        }
    }

    // 재연결 로직 (쿠키가 매번 새로 실리므로 토큰을 다시 받을 필요가 없다)
    tryReconnect() {
        if (this.reconnectAttempts >= this.maxReconnectAttempts) {
            console.log('재연결 시도 횟수 초과');
            return;
        }

        this.reconnectAttempts++;
        const delay = Math.min(1000 * Math.pow(2, this.reconnectAttempts), 30000);

        console.log(`${delay}ms 후 재연결 시도 (${this.reconnectAttempts}/${this.maxReconnectAttempts})`);

        setTimeout(() => {
            this.connect();
        }, delay);
    }

    formatTime(isoString) {
        const date = new Date(isoString);
        return date.toLocaleString('ko-KR');
    }
}

// 사용
const notificationClient = new NotificationClient();
notificationClient.onNotification = (notification) => {
    console.log('새 알림:', notification);
};

// 페이지 로드 시 연결
document.addEventListener('DOMContentLoaded', () => {
    notificationClient.connect();
});
