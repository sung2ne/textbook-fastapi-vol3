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
