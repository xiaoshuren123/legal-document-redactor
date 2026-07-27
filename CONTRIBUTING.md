# Contributing

感谢你考虑参与 Legal Document Redactor。

## 提交问题

- 普通缺陷和功能建议可以创建 GitHub Issue。
- 安全问题必须按照 [SECURITY.md](SECURITY.md) 私下报告。
- 不要上传真实合同、诉讼材料、个人信息、密钥或映射表。
- 复现材料必须使用最小化的合成数据。

## 开发环境

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

按 [README.md](README.md) 安装需要的 spaCy 语言模型。

## 提交代码

1. 从最新主分支创建主题分支。
2. 只处理一个明确问题，避免混入无关格式化。
3. 为行为变化补充或更新测试。
4. 使用完全虚构的测试姓名、机构、地址、账号和联系方式。
5. 运行 `python -m pytest`。
6. 在 pull request 中说明风险、验证结果和已知限制。

提交贡献即表示你有权提交相关内容，并同意按照本项目的 Apache License 2.0 授权该贡献。
