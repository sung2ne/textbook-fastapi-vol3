// Alpine이 시작할 때 전역 스토어를 등록한다
document.addEventListener('alpine:init', () => {
    Alpine.store('chat', {
        isOpen: false,

        toggle() {
            this.isOpen = !this.isOpen;
        },

        // 다른 화면에서 챗봇에게 질문을 넘긴다. 위젯이 chat-ask 이벤트를 듣는다.
        ask(text) {
            this.isOpen = true;
            window.dispatchEvent(new CustomEvent('chat-ask', { detail: text }));
        }
    });
});

// htmx 요청이 오류 응답을 받으면 토스트로 알린다
document.addEventListener('htmx:responseError', () => {
    window.dispatchEvent(new CustomEvent('show-toast', {
        detail: { type: 'error', title: '요청 실패', message: '요청 처리 중 오류가 발생했습니다.' }
    }));
});
