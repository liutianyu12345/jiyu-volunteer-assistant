"use strict";

(() => {
  const format = new Intl.NumberFormat("zh-CN");
  let metadata;
  let active;

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function addSource(list, title, source, locator) {
    const item = node("li");
    const link = node("a", title + " · " + source.publisher);
    link.href = source.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.title = source.title;
    item.append(link);
    if (locator) item.append(document.createTextNode(" · " + locator));
    list.append(item);
  }

  function rankLabel(reference) {
    if (reference.rank_low !== null) {
      return "同分位次 " + format.format(reference.rank_low) + "–" + format.format(reference.rank);
    }
    return reference.rank === null ? "暂无位次" : "最低分位次 " + format.format(reference.rank);
  }

  function recommendationCard(item) {
    const card = node("article", "", "official-item");
    card.append(node("h4", item.major));
    const electives = item.required_electives.length ? item.required_electives.join("、") : "不限";
    card.append(node("p", item.college + " · " + item.group_code + " 专业组 · 计划 " + item.quota + " 人"));
    card.append(node("p", "首选 " + item.first_subject + " · 再选 " + electives
      + (item.major_code ? " · 专业代号 " + item.major_code : ""), "hint"));
    if (item.matched_keywords.length) {
      card.append(node("p", "匹配关键词 " + item.matched_keywords.join("、"), "hint"));
    }
    if (item.notes) card.append(node("p", item.notes, "hint"));

    const details = node("details");
    details.append(node("summary", "查看官方来源"));
    const links = node("ul", "", "source-list");
    addSource(links, "招生计划原文", item.source, item.group_code + " 专业组");
    const ref = item.reference;
    if (ref) {
      card.append(node("p", ref.year + " 年" + ref.level + "最低分 " + ref.score + " · " + rankLabel(ref)));
      if (ref.rank_difference !== null) {
        const delta = ref.rank_difference;
        const label = delta === 0
          ? (ref.rank_low === null ? "你的位次与参考位次相同" : "你的位次落在该分数的同分区间")
          : "你的位次比参考" + (ref.rank_low === null ? "位次" : "区间边界")
            + (delta > 0 ? "靠前 " : "靠后 ") + format.format(Math.abs(delta)) + " 位";
        card.append(node("p", label, "hint"));
      }
      addSource(links, ref.level + "数据原文", ref.source, ref.locator);
      if (ref.rank_source) {
        addSource(links, "逐分段统计表", ref.rank_source, "第 1 页 · " + ref.score + " 分");
      }
    } else {
      card.append(node("p", "暂无可对照的录取位次", "hint"));
    }
    details.append(links);
    card.append(details);
    return card;
  }

  function renderResults(target, data, query, changePage) {
    target.replaceChildren();
    if (!data.total) {
      target.append(node("p", "已收录院校中没有符合当前条件的专业。可调整关键词或院校筛选。", "hint"));
      return;
    }
    const pages = Math.ceil(data.total / data.page_size);
    target.append(node("p", "找到 " + data.total + " 个选科匹配的选项。"
      + (query.rank ? "位次差供参考，专业组区间按官方逐分段表换算。" : "填入同科类位次后可比较历史参考。"), "hint"));
    for (const item of data.items) target.append(recommendationCard(item));
    if (pages > 1) {
      const navigation = node("div", "", "pagination");
      const previous = node("button", "上一页", "quiet");
      const next = node("button", "下一页", "quiet");
      previous.type = next.type = "button";
      previous.disabled = data.page <= 1;
      next.disabled = data.page >= pages;
      previous.addEventListener("click", () => changePage(data.page - 1));
      next.addEventListener("click", () => changePage(data.page + 1));
      navigation.append(previous, node("span", data.page + " / " + pages), next);
      target.append(navigation);
    }
  }

  function buildQueryCard(info) {
    const card = byId("jiangsu-template").content.firstElementChild.cloneNode(true);
    const form = card.querySelector("form");
    const controls = form.elements;
    const fields = card.querySelector("[data-electives]");
    const results = card.querySelector("[data-results]");
    const submit = card.querySelector("[data-filter]");
    const settings = card.querySelector(".official-controls");
    const selectedElectives = () => [...fields.querySelectorAll("input:checked")].map(input => input.value);
    const profile = () => ({
      first_subject: controls.first_subject.value || null,
      electives: selectedElectives(),
      rank: controls.rank.validity.valid && controls.rank.value ? Number(controls.rank.value) : null,
      keyword: controls.keyword.value.trim(),
      college: controls.college.value,
    });
    function showProfile() {
      const selected = profile();
      const known = [
        selected.first_subject && "首选 " + selected.first_subject,
        selected.electives.length && "再选 " + selected.electives.join("、"),
        selected.rank && "位次 " + format.format(selected.rank),
      ].filter(Boolean);
      card.querySelector("[data-profile]").textContent = known.length
        ? known.join("  /  ") : "先确认首选科目和两门再选科目";
    }

    card.querySelector("[data-coverage]").textContent = info.year + " 年 · " + info.colleges.length
      + " 所院校 · " + info.row_count + " 条招生计划";
    for (const subject of info.electives) {
      const label = node("label");
      const input = node("input");
      input.type = "checkbox";
      input.value = subject;
      label.append(input, document.createTextNode(subject));
      fields.append(label);
    }
    for (const college of info.colleges) controls.college.add(new Option(college.name, college.id));

    let sequence = 0;
    const clearResults = () => {
      sequence += 1;
      submit.disabled = !controls.first_subject.value || selectedElectives().length !== 2;
      results.replaceChildren();
      showProfile();
      rememberExchange();
    };
    async function filter(page = 1) {
      const electives = selectedElectives();
      if (electives.length !== 2) {
        results.replaceChildren(node("p", "请勾选两门再选科目。", "hint"));
        return;
      }
      const query = {
        first_subject: controls.first_subject.value,
        electives, rank: controls.rank.value ? Number(controls.rank.value) : null,
        college: controls.college.value, keyword: controls.keyword.value.trim(), page,
      };
      const ticket = ++sequence;
      submit.disabled = true;
      results.replaceChildren(node("p", "正在查询已收录的官方资料…", "hint"));
      try {
        const data = await jsonRequest("/api/jiangsu/recommendations", "POST", query);
        if (sequence === ticket) {
          renderResults(results, data, query, filter);
          results.firstElementChild?.scrollIntoView({ block: "nearest" });
        }
      } catch (error) {
        if (sequence === ticket) results.textContent = error.message;
      } finally {
        if (sequence === ticket) submit.disabled = false;
      }
    }
    form.addEventListener("input", event => {
      if (event.target.type === "checkbox" && selectedElectives().length > 2) {
        event.target.checked = false;
        results.replaceChildren(node("p", "已选两门。请先取消一门再更换。", "hint"));
        return;
      }
      clearResults();
    });
    form.addEventListener("submit", event => {
      event.preventDefault();
      filter();
    });
    submit.addEventListener("click", () => {
      if (!form.checkValidity()) settings.open = true;
      form.requestSubmit();
    });

    function apply(prefill) {
      if (prefill.first_subject !== undefined) controls.first_subject.value = prefill.first_subject ?? "";
      if (prefill.rank !== undefined) controls.rank.value = prefill.rank ?? "";
      if (prefill.keyword !== undefined) controls.keyword.value = prefill.keyword;
      if (prefill.college !== undefined) controls.college.value = prefill.college;
      if (prefill.electives !== undefined) {
        for (const input of fields.querySelectorAll("input")) input.checked = prefill.electives.includes(input.value);
      }
      clearResults();
    }

    return { card, apply, profile };
  }

  window.jiangsuProfile = () => active?.card.isConnected ? active.profile() : null;

  window.showJiangsu = async (prefill = {}, continueFlow = false) => {
    try {
      metadata ??= await request("/api/jiangsu/catalog");
      chatTopic = "jiangsu";
      byId("chat-input").placeholder = "继续说你的首选科目、再选科目或专业兴趣…";
      if (!continueFlow || !active?.card.isConnected) active = buildQueryCard(metadata);
      active.apply(prefill);
      byId("welcome").hidden = true;
      byId("messages").append(active.card);
      rememberExchange();
      scrollThread();
    } catch (error) {
      showNotice(error.message || "暂时无法读取江苏招生数据。", true);
    }
  };

  async function begin() {
    if (active?.card.isConnected && chatTopic === "jiangsu") {
      active.card.scrollIntoView({ block: "nearest" });
      return;
    }
    addMessage("assistant", "可以查江苏 2026 年普通本科批。先确认首选科目，你选的是物理还是历史？");
    await window.showJiangsu();
    addQuickReplies(["物理", "历史"]);
  }

  byId("open-jiangsu").addEventListener("click", begin);
  byId("example-official").addEventListener("click", begin);
})();
