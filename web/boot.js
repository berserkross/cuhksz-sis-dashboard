// A failed module request must not leave the initial loading message on screen.
try {
  await import('./app.js')
} catch {
  const error = document.getElementById('error')
  const retry = document.createElement('button')
  retry.type = 'button'
  retry.className = 'border'
  retry.textContent = '重新加载'
  retry.onclick = () => location.reload()
  error.replaceChildren('页面组件加载失败。请检查本机服务是否仍在运行。', retry)
  error.hidden = false
  document.getElementById('count').textContent = '页面尚未就绪'
}
