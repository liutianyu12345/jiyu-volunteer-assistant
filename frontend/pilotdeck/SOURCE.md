# PilotDeck UI 来源

本目录的部分对话组件基于 [OpenBMB/PilotDeck](https://github.com/OpenBMB/PilotDeck) 的 `8492d17be5e497c9dc11b4b57191fa3448eb5984`。上游项目的许可证和版权声明保存在 [LICENSE](./LICENSE)。PilotDeck 的贡献者保留其作品的版权。

- `src/upstream/view/StreamingScrollViewport.tsx`、`src/upstream/hooks/` 和 `src/upstream/utils/disclosureInteraction.ts` 对应上游 `ui/src/components/chat/` 内的同名文件。
- `src/upstream/utils/ime.ts` 和 `clipboard.ts` 对应上游 `ui/src/utils/` 内的同名文件。
- `src/Chat.jsx` 的输入区域和消息呈现根据上游的 `Composer.tsx`、`MessageRow.tsx` 改编，保留输入面板结构、工具栏和消息交互的组织方式。这里使用本项目的附件和业务接口。

PilotDeck 界面源码采用 AGPL-3.0。该界面的志愿查询和填报流程连接本项目的 FastAPI 后端。
