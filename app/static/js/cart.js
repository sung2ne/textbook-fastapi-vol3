async function addToCart(productId, quantity = 1) {
    try {
        const response = await fetch('/api/cart/add', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                product_id: productId,
                quantity: quantity
            })
        });

        const data = await response.json();

        if (response.ok) {
            // 성공
            updateCartBadge(data.cart_quantity);
            showToast('장바구니에 담았습니다');
        } else {
            // 실패
            // 422(입력값 오류)의 detail은 문자열이 아니라 목록이라 그대로 보이지 않습니다
            const message = typeof data.detail === 'string' ? data.detail : '수량을 확인해 주세요';
            showToast(message, 'error');
        }
    } catch (error) {
        showToast('네트워크 오류가 발생했습니다', 'error');
    }
}

function updateCartBadge(count) {
    const badge = document.getElementById('cart-badge');
    if (badge) {
        badge.textContent = count;
        badge.style.display = count > 0 ? 'inline' : 'none';
    }
}

function showToast(message, type = 'success') {
    // Bootstrap Toast 또는 커스텀 알림
    alert(message);  // 간단히 alert 사용
}
