# Cocos Creator 3.8 · Web Desktop

P1 交付通信契约。将 [world.ts](../shared/world.ts) 复制到客户端 assets/scripts 下，用同目录脚本导入。下面的函数将校验过版本和序号的消息交给展示层，返回清理函数，组件销毁时调用。JSON.parse 的类型断言不验证内容，开发时可用共享 Schema 校验。

```ts
import type { Message } from "./world";

export function observe(render: (m: Message) => void) {
  let stopped = false, delay = 500;
  let ws: WebSocket;
  function open() {
    if (stopped) return;
    let run = "", seq = -1;
    ws = new WebSocket("ws://127.0.0.1:8000/ws/v1/world");
    ws.onmessage = ev => {
      const m = JSON.parse(ev.data) as Message;
      if (m.protocol_version !== "1.0") {
        stopped = true;
        ws.close();
        throw new Error("请升级客户端协议");
      }
      if (m.message_type === "WORLD_SNAPSHOT") {
        run = m.run_id;
        delay = 500;
      } else if (m.run_id !== run ||
                 m.sequence !== seq + Number(m.message_type === "WORLD_EVENT")) {
        ws.close();
        return;
      }
      seq = m.sequence;
      render(m);
    };
    ws.onclose = () => {
      if (!stopped) setTimeout(open, delay);
      delay = Math.min(10000, delay * 2);
    };
  }
  open();
  return () => { stopped = true; ws.close(); };
}
```

先用 `python scripts/ws_client.py --count 3` 验证服务。客户端只消费已提交数据，用快照重建节点，按 [协议](../docs/PROTOCOL.md) 处理增量和时间校正。P1 未创建实际场景或美术资产。
