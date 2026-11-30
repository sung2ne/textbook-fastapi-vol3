async function sendFeedback(productId, type) {
    try {
        await fetch('/api/recommendations/feedback', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ product_id: productId, feedback: type })
        });
    } catch (error) {
        // 피드백은 실패해도 화면에 영향을 주지 않습니다
    }
}
