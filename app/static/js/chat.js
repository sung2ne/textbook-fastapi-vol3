class ChatHistory {
    constructor(roomId) {
        this.roomId = roomId;
        this.oldestMessageId = null;
        this.hasMore = true;
        this.loading = false;
    }

    // 연결 직후 history 이벤트로 받은 최근 메시지를 기준으로 삼는다
    setInitial(messages) {
        this.oldestMessageId = messages.length > 0 ? messages[0].id : null;
        this.hasMore = messages.length >= 50;
    }

    async loadMessages() {
        if (this.loading || !this.hasMore) return [];

        this.loading = true;

        try {
            let url = `/chat/rooms/${this.roomId}/messages?limit=50`;
            if (this.oldestMessageId) {
                url += `&before_id=${this.oldestMessageId}`;
            }

            const response = await fetch(url);
            const data = await response.json();

            if (data.messages.length > 0) {
                this.oldestMessageId = data.messages[0].id;
            }

            if (data.messages.length < 50) {
                this.hasMore = false;
            }

            return data.messages;
        } finally {
            this.loading = false;
        }
    }
}

function formatTime(isoString) {
    return new Date(isoString).toLocaleTimeString('ko-KR', {
        hour: '2-digit',
        minute: '2-digit'
    });
}

function groupMessagesByDate(messages) {
    const groups = {};

    messages.forEach(msg => {
        const date = new Date(msg.created_at).toLocaleDateString('ko-KR');
        if (!groups[date]) {
            groups[date] = [];
        }
        groups[date].push(msg);
    });

    return groups;
}

// 메시지 하나를 요소로 만든다 (글은 textContent로만 넣는다)
function createMessageElement(msg, currentUserId) {
    const el = document.createElement('div');
    el.className = 'message ' + (msg.sender_id === currentUserId ? 'sent' : 'received');
    el.dataset.messageId = msg.id;

    const sender = document.createElement('span');
    sender.className = 'sender';
    sender.textContent = msg.sender_name;

    const content = document.createElement('span');
    content.className = 'content';
    content.textContent = msg.content;

    const time = document.createElement('span');
    time.className = 'time';
    time.textContent = formatTime(msg.created_at);

    el.append(sender, content, time);

    // 내가 보낸 메시지에는 읽음 표시 칸을 둔다 (Ch 05에서 상대가 읽으면 채운다)
    if (msg.sender_id === currentUserId) {
        const status = document.createElement('span');
        status.className = 'read-status';
        status.textContent = msg.is_read ? '읽음' : '';
        el.appendChild(status);
        if (msg.is_read) el.classList.add('read');
    }

    return el;
}

// 날짜 구분선과 함께 컨테이너에 그린다 (prepend가 true이면 맨 위에 끼운다)
// 이미 그려 둔 날짜와 이어지는 묶음에는 구분선을 다시 만들지 않는다
function renderMessages(container, messages, currentUserId, prepend = false) {
    const fragment = document.createDocumentFragment();
    const groups = Object.entries(groupMessagesByDate(messages));

    // 뒤에 붙일 때는 지금 맨 아래에 있는 구분선의 날짜가 출발점이다
    let lastDate = null;
    if (!prepend) {
        const dividers = container.querySelectorAll('.date-divider');
        lastDate = dividers.length ? dividers[dividers.length - 1].dataset.date : null;
    }

    for (const [date, msgs] of groups) {
        if (date !== lastDate) {
            const divider = document.createElement('div');
            divider.className = 'date-divider';
            divider.dataset.date = date;
            divider.textContent = date;
            fragment.appendChild(divider);
        }
        lastDate = date;

        msgs.forEach(msg => fragment.appendChild(createMessageElement(msg, currentUserId)));
    }

    if (prepend) {
        // 위에 끼우는 묶음의 마지막 날짜가 지금 맨 위 구분선과 같으면, 옛 구분선을 지워 하나로 잇는다
        const first = container.querySelector('.date-divider');
        if (first && groups.length > 0 && groups[groups.length - 1][0] === first.dataset.date) {
            first.remove();
        }
        container.prepend(fragment);
    } else {
        container.appendChild(fragment);
    }
}

// 맨 위까지 올렸을 때 이전 메시지를 불러와 위에 끼운다 (보던 자리는 그대로 둔다)
async function loadOlderMessages(chatHistory, container, currentUserId) {
    if (!chatHistory.hasMore || chatHistory.loading) return;

    const older = await chatHistory.loadMessages();
    if (older.length === 0) return;

    const before = container.scrollHeight;
    renderMessages(container, older, currentUserId, true);
    container.scrollTop = container.scrollHeight - before;
}

class ChatClient {
    constructor(roomId, userId, container) {
        this.roomId = roomId;
        this.userId = userId;
        this.container = container;
        this.ws = null;
        this.unreadMessageIds = [];
        this.chatHistory = new ChatHistory(roomId);
    }

    connect() {
        const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
        this.ws = new WebSocket(`${scheme}://${location.host}/ws/chat/${this.roomId}`);

        this.ws.onmessage = (event) => {
            const data = JSON.parse(event.data);
            this.handleMessage(data);
        };

        // 서버가 거절하거나 닫으면 이유를 알리고 입력을 막는다 (코드는 Ch 03의 표)
        this.ws.onclose = (event) => {
            this.showNotice(this.closeReason(event.code));
            this.setInputEnabled(false);
        };

        // 가려져 있던 탭이 다시 보이면 쌓아 둔 읽음 처리를 보낸다
        document.addEventListener('visibilitychange', () => {
            if (this.isVisible()) this.markAllAsRead();
        });

        // 맨 위까지 올리면 이전 메시지를 이어서 불러온다
        this.container.addEventListener('scroll', () => {
            if (this.container.scrollTop === 0) {
                loadOlderMessages(this.chatHistory, this.container, this.userId);
            }
        });

        this.bindInput();
    }

    handleMessage(data) {
        switch (data.type) {
            case 'history':
                // 연결(재연결 포함) 직후의 최근 메시지: 화면을 비우고 그린다
                this.container.replaceChildren();
                renderMessages(this.container, data.messages, this.userId);
                this.chatHistory.setInitial(data.messages);
                this.scrollToBottom();

                // 내가 보낸 게 아니고 아직 읽지 않은 메시지는 읽음 처리 대기열에 넣는다
                this.unreadMessageIds = data.messages
                    .filter(m => m.sender_id !== this.userId && !m.is_read)
                    .map(m => m.id);
                if (this.isVisible()) this.markAllAsRead();
                break;

            case 'new_message': {
                // renderMessages는 Ch 04에서 만든 함수 (글은 textContent로 넣는다)
                const wasAtBottom = this.isNearBottom();
                renderMessages(this.container, [data.message], this.userId);
                if (wasAtBottom || data.message.sender_id === this.userId) this.scrollToBottom();

                // 내가 보낸 게 아니고, 화면에 있으면 바로 읽음 처리
                if (data.message.sender_id !== this.userId && this.isVisible()) {
                    this.markAsRead([data.message.id]);
                } else if (data.message.sender_id !== this.userId) {
                    // 나중에 읽음 처리할 메시지 저장
                    this.unreadMessageIds.push(data.message.id);
                }
                break;
            }

            case 'messages_read':
                // 상대가 내 메시지를 읽음: 화면 표시만 바꾼다
                this.updateReadStatus(data.message_ids);
                break;

            case 'all_messages_read':
                // 상대가 내 메시지를 모두 읽음: 내가 보낸 메시지의 표시만 바꾼다
                this.container.querySelectorAll('.message.sent').forEach(el => {
                    this.markElementRead(el);
                });
                break;

            case 'user_joined':
                if (data.user_id !== this.userId) this.showNotice(`${data.user_name}님이 입장했습니다.`);
                break;

            case 'user_left':
                this.showNotice(`${data.user_name}님이 퇴장했습니다.`);
                break;

            case 'room_closed':
                this.showNotice('상담이 종료되었습니다.');
                this.setInputEnabled(false);
                break;

            case 'error':
                this.showNotice(data.message);
                break;
        }
    }

    // 메시지 전송: 보냈으면 true
    sendMessage(content) {
        const text = content.trim();
        if (!text || this.ws.readyState !== WebSocket.OPEN) return false;

        this.ws.send(JSON.stringify({ type: 'send_message', content: text }));
        return true;
    }

    // 입력창: Enter 또는 전송 단추로 보낸다 (한글 조합 중의 Enter는 무시한다)
    bindInput() {
        const input = document.getElementById('message-input');
        const button = document.getElementById('send-button');

        const submit = () => {
            if (this.sendMessage(input.value)) input.value = '';
        };

        button.addEventListener('click', submit);
        input.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
                e.preventDefault();
                submit();
            }
        });
    }

    setInputEnabled(enabled) {
        document.getElementById('message-input').disabled = !enabled;
        document.getElementById('send-button').disabled = !enabled;
    }

    // 안내 문구 한 줄 (서버가 보낸 이름·글이 섞이므로 textContent로 넣는다)
    showNotice(text) {
        const el = document.createElement('div');
        el.className = 'chat-notice';
        el.textContent = text;
        this.container.appendChild(el);
        this.scrollToBottom();
    }

    closeReason(code) {
        if (code === 4401) return '로그인이 필요합니다.';
        if (code === 4403) return '이 채팅방에 접근할 수 없습니다.';
        if (code === 4404) return '없는 채팅방입니다.';
        if (code === 1008) return '메시지를 너무 빠르게 보내 연결이 닫혔습니다.';
        return '연결이 끊겼습니다. 페이지를 새로 고쳐 다시 연결하세요.';
    }

    isNearBottom() {
        const c = this.container;
        return c.scrollHeight - c.scrollTop - c.clientHeight < 80;
    }

    scrollToBottom() {
        this.container.scrollTop = this.container.scrollHeight;
    }

    markAsRead(messageIds) {
        if (messageIds.length === 0) return;

        this.ws.send(JSON.stringify({
            type: 'read_messages',
            message_ids: messageIds
        }));

        // 로컬 상태 업데이트
        this.unreadMessageIds = this.unreadMessageIds.filter(
            id => !messageIds.includes(id)
        );
    }

    // 내가 아직 읽음 처리하지 않은 메시지를 모두 읽음 처리 (서버로 전송)
    markAllAsRead() {
        if (this.unreadMessageIds.length === 0) return;

        this.ws.send(JSON.stringify({ type: 'read_all' }));
        this.unreadMessageIds = [];
    }

    isVisible() {
        return document.visibilityState === 'visible';
    }

    updateReadStatus(messageIds) {
        messageIds.forEach(id => {
            const msgEl = this.container.querySelector(`[data-message-id="${id}"]`);
            if (msgEl) {
                this.markElementRead(msgEl);
            }
        });
    }

    markElementRead(msgEl) {
        msgEl.classList.add('read');
        const statusEl = msgEl.querySelector('.read-status');
        if (statusEl) {
            statusEl.textContent = '읽음';
        }
    }
}

class TypingIndicator {
    constructor(websocket, idleMs = 3000, resendMs = 3000) {
        this.ws = websocket;
        this.idleMs = idleMs;        // 이 시간 동안 입력이 없으면 입력 멈춤으로 본다
        this.resendMs = resendMs;    // 입력이 이어지는 동안 true를 다시 보내는 간격
        this.isTyping = false;
        this.lastSent = 0;
        this.idleTimer = null;
        this.typingUsers = new Map();  // user_id -> { name, timeout }
    }

    // 입력 시작 (입력할 때마다 호출)
    startTyping() {
        const now = Date.now();

        if (!this.isTyping || now - this.lastSent >= this.resendMs) {
            this.isTyping = true;
            this.lastSent = now;
            this.sendTypingStatus(true);
        }

        // 타이머 리셋
        this.resetIdleTimer();
    }

    // 입력 멈춤
    stopTyping() {
        if (this.isTyping) {
            this.isTyping = false;
            this.sendTypingStatus(false);
            this.clearIdleTimer();
        }
    }

    // 서버에 타이핑 상태 전송
    sendTypingStatus(isTyping) {
        if (this.ws.readyState !== WebSocket.OPEN) return;

        this.ws.send(JSON.stringify({
            type: 'typing',
            is_typing: isTyping
        }));
    }

    // 입력이 멈췄는지 보는 타이머 리셋 (입력 중 계속 호출)
    resetIdleTimer() {
        this.clearIdleTimer();
        this.idleTimer = setTimeout(() => {
            this.stopTyping();
        }, this.idleMs);
    }

    clearIdleTimer() {
        if (this.idleTimer) {
            clearTimeout(this.idleTimer);
            this.idleTimer = null;
        }
    }

    // 다른 사용자 타이핑 상태 처리
    handleUserTyping(userId, userName, isTyping) {
        const prev = this.typingUsers.get(userId);
        if (prev) {
            clearTimeout(prev.timeout);
        }

        if (isTyping) {
            this.typingUsers.set(userId, {
                name: userName,
                // 5초 안에 true가 다시 오지 않으면 자동으로 지운다
                timeout: setTimeout(() => {
                    this.typingUsers.delete(userId);
                    this.updateTypingDisplay();
                }, 5000)
            });
        } else {
            this.typingUsers.delete(userId);
        }

        this.updateTypingDisplay();
    }

    // 타이핑 표시 업데이트
    updateTypingDisplay() {
        const indicator = document.getElementById('typing-indicator');
        if (!indicator) return;

        if (this.typingUsers.size === 0) {
            indicator.style.display = 'none';
            return;
        }

        const names = Array.from(this.typingUsers.values()).map(u => u.name);
        let text = '';

        if (names.length === 1) {
            text = `${names[0]}님이 입력 중`;
        } else if (names.length === 2) {
            text = `${names[0]}님, ${names[1]}님이 입력 중`;
        } else {
            text = `${names[0]}님 외 ${names.length - 1}명이 입력 중`;
        }

        // 움직이는 점은 .typing-dots가 맡으므로 글자는 「입력 중」으로 끝낸다. 이름은 사용자가 정한 값이므로 textContent로 넣는다
        indicator.querySelector('.typing-text').textContent = text;
        indicator.style.display = 'block';
    }
}

class TypingChatClient extends ChatClient {
    connect() {
        super.connect();
        // this.ws는 부모의 connect()가 만든다. 그 뒤에 인디케이터를 만든다
        this.typingIndicator = new TypingIndicator(this.ws);
    }

    bindInput() {
        super.bindInput();
        const input = document.getElementById('message-input');

        // 키 입력 시 타이핑 알림
        input.addEventListener('input', () => {
            this.typingIndicator.startTyping();
        });

        // 포커스 해제 시 타이핑 중지
        input.addEventListener('blur', () => {
            this.typingIndicator.stopTyping();
        });
    }

    // 메시지를 보내면 타이핑 중지
    sendMessage(content) {
        const sent = super.sendMessage(content);
        if (sent) this.typingIndicator.stopTyping();
        return sent;
    }

    handleMessage(data) {
        if (data.type === 'user_typing') {
            this.typingIndicator.handleUserTyping(data.user_id, data.user_name, data.is_typing);
            return;
        }
        if (data.type === 'user_left') {
            // 나간 사용자의 입력 표시는 바로 지운다
            this.typingIndicator.handleUserTyping(data.user_id, data.user_name, false);
        }
        super.handleMessage(data);
    }
}

// 채팅 화면(#chat-app)이 있는 페이지에서만 연결한다
document.addEventListener('DOMContentLoaded', () => {
    const app = document.getElementById('chat-app');
    if (!app) return;

    const client = new TypingChatClient(
        Number(app.dataset.roomId),
        Number(app.dataset.userId),
        document.getElementById('messages')
    );
    client.connect();
});
