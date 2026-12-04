const token = document.querySelector('meta[name="session-token"]').content;
const queue = [];
let runId = "";
let pollTimer = 0;
let filterTimer = 0;

const picker = document.querySelector("#picker");
const fileInput = document.querySelector("#files");
const queueList = document.querySelector("#queue");
const startButton = document.querySelector("#start");
const formError = document.querySelector("#form-error");
const progress = document.querySelector("#progress");
const results = document.querySelector("#results");
const cards = document.querySelector("#cards");
const viewer = document.querySelector("#viewer");

document.querySelector("#browse").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => addFiles(fileInput.files));
const drop = document.querySelector("#drop");
drop.addEventListener("dragover", (event) => {
  event.preventDefault();
});
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  addFiles(event.dataTransfer.files);
});
startButton.addEventListener("click", startRun);
document.querySelector("#search").addEventListener("input", scheduleResults);
document.querySelector("#filter-ratio").addEventListener("change", scheduleResults);
document.querySelector("#only-review").addEventListener("change", scheduleResults);
document.querySelector("#download-zip").addEventListener("click", () => {
  if (!runId) return;
  window.location = `/download/${runId}/bundle?disposition=attachment`;
});
document.querySelector("#close-viewer").addEventListener("click", () => viewer.close());
document.querySelector("#close-explain").addEventListener("click", () => {
  document.querySelector("#explain").close();
});

function addFiles(list) {
  for (const file of list) {
    queue.push(file);
  }
  fileInput.value = "";
  renderQueue();
}

function renderQueue() {
  queueList.replaceChildren();
  queue.forEach((file, index) => {
    const item = document.createElement("li");
    const img = document.createElement("img");
    img.alt = "";
    img.src = URL.createObjectURL(file);
    const name = document.createElement("div");
    name.textContent = file.name;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "移除";
    remove.addEventListener("click", () => {
      queue.splice(index, 1);
      renderQueue();
    });
    item.append(img, name, remove);
    queueList.append(item);
  });
  startButton.disabled = queue.length < 2;
}

async function startRun() {
  formError.textContent = "";
  startButton.disabled = true;
  progress.hidden = false;
  document.querySelector("#phase").textContent = "准备中";
  document.querySelector("#counts").textContent = "0%";
  document.querySelector("#summary").textContent = "正在提交";
  setBar(0);
  const body = new FormData();
  const requestToken = crypto.randomUUID();
  queue.forEach((file) => body.append("files", file, file.name));
  body.append("request_token", requestToken);
  body.append("channel", document.querySelector("#fluorescence").checked ? "green" : "gray");
  body.append("min_display_ratio", document.querySelector("#ratio").value);
  const response = await fetch("/api/run", {
    method: "POST",
    headers: { "X-Session-Token": token },
    body,
  });
  const payload = await response.json().catch(() => ({}));
  if (response.status === 409 && payload.detail && payload.detail.run_id) {
    runId = payload.detail.run_id;
    tick();
    return;
  }
  if (!response.ok) {
    const detail = payload.detail;
    formError.textContent = (detail && detail.message) || detail || "无法开始检测";
    startButton.disabled = queue.length < 2;
    return;
  }
  runId = payload.run_id;
  document.querySelector("#filter-ratio").value = document.querySelector("#ratio").value;
  tick();
}

async function tick() {
  window.clearTimeout(pollTimer);
  const home = await fetch("/api/home").then((response) => response.json());
  renderHome(home.run);
  const running = home.run && home.run.status === "running";
  if (home.run) {
    await loadResults(home.run.run_id);
  }
  pollTimer = window.setTimeout(tick, running ? 400 : 5000);
}

function setBar(percent) {
  const value = Math.max(0, Math.min(100, percent));
  document.querySelector("#bar").style.width = `${value}%`;
  const track = document.querySelector("#bar-track");
  track.setAttribute("aria-valuenow", String(value));
}

function progressPercent(run) {
  if (run.status === "completed") return 100;
  const featureTotal = Number(run.image_count || 0);
  const featureDone = Math.min(Number(run.feature_done || 0), featureTotal);
  const pairTotal = Number(run.pair_total || 0);
  const pairDone = Math.min(Number(run.pair_done || 0), pairTotal);
  const total = featureTotal + pairTotal + 1;
  if (total <= 1 && featureTotal === 0) return 0;
  let done = featureDone + pairDone;
  if (run.phase === "export") done += 1;
  const percent = Math.round((100 * done) / total);
  return run.status === "running" ? Math.min(percent, 99) : percent;
}

function renderHome(run) {
  const idle = !run;
  progress.hidden = idle;
  results.hidden = idle;
  if (!run) return;
  runId = run.run_id;
  const running = run.status === "running";
  const phaseText = {
    completed: "已完成",
    interrupted: "已中断",
    failed: "失败",
  }[run.status] || run.phase_label || run.status;
  document.querySelector("#phase").textContent = phaseText;
  const percent = progressPercent(run);
  if (running && run.phase === "features") {
    document.querySelector("#counts").textContent =
      `图片 ${run.feature_done || 0} / ${run.image_count} · ${percent}%`;
  } else {
    document.querySelector("#counts").textContent =
      `${run.pair_done} / ${run.pair_total} 对 · 命中 ${run.hit_count} · ${percent}%`;
  }
  setBar(percent);
  const statusText = {
    running: "检测进行中",
    completed: "这一批已完成，可以重新选择图片",
    failed: run.error_summary || "检测失败",
    interrupted: "上次检测已中断",
  }[run.status] || "";
  document.querySelector("#summary").textContent = statusText;
  const rejected = document.querySelector("#rejected");
  rejected.replaceChildren();
  (run.rejected || []).forEach((item) => {
    const li = document.createElement("li");
    li.textContent = `${item.filename}：${item.reason}`;
    rejected.append(li);
  });
  document.querySelector("#download-zip").disabled = !run.zip_ready;
  document.querySelector("#browse").disabled = running;
  startButton.disabled = running || queue.length < 2;
}

function scheduleResults() {
  window.clearTimeout(filterTimer);
  filterTimer = window.setTimeout(() => {
    if (runId) loadResults(runId);
  }, 200);
}

async function loadResults(id) {
  const params = new URLSearchParams({
    run_id: id,
    limit: "100",
    q: document.querySelector("#search").value,
    min_ratio: document.querySelector("#filter-ratio").value,
  });
  if (document.querySelector("#only-review").checked) {
    params.set("tier", "review");
  }
  const response = await fetch(`/api/results?${params}`);
  if (!response.ok) return;
  const payload = await response.json();
  cards.replaceChildren();
  groupByAlgorithm(payload.items).forEach((group) => {
    const fold = document.createElement("details");
    fold.className = "algorithm-fold";
    fold.open = group.items.length > 0;
    const summary = document.createElement("summary");
    summary.textContent = `${group.label}（${group.items.length}）`;
    const list = document.createElement("div");
    list.className = "algorithm-cards";
    if (group.items.length === 0) {
      const empty = document.createElement("p");
      empty.className = "hint";
      empty.textContent = "没有相似图组";
      list.append(empty);
    } else {
      group.items.forEach((item) => list.append(renderCard(item)));
    }
    fold.append(summary, list);
    cards.append(fold);
  });
  const anomalies = payload.anomalies || {};
  const entries = [...(anomalies.undetermined || []), ...(anomalies.failed || [])];
  const box = document.querySelector("#anomalies");
  const list = document.querySelector("#anomaly-list");
  list.replaceChildren();
  box.hidden = entries.length === 0;
  entries.forEach((item) => {
    const li = document.createElement("li");
    const pair = Array.isArray(item.pair) ? item.pair.join(" ↔ ") : "";
    li.textContent = pair ? `${pair}：${item.reason}` : item.reason;
    list.append(li);
  });
}

function groupByAlgorithm(items) {
  const folds = [
    { id: "similarity", label: "相似变换", algorithms: ["identity", "similarity-ransac-v1", "similarity"] },
    { id: "mirror", label: "镜像", algorithms: ["mirror", "mirror_nonrigid"] },
    { id: "nonrigid", label: "非刚性形变", algorithms: ["nonrigid"] },
  ].map((fold) => ({ ...fold, items: [] }));
  items.forEach((item) => {
    if (item.found === false) return;
    const id = item.algorithm || (item.transform === "identity" ? "identity" : "similarity-ransac-v1");
    const fold = folds.find((entry) => entry.algorithms.includes(id)) || folds[0];
    fold.items.push(item);
  });
  return folds;
}

function renderCard(item) {
    const card = document.createElement("article");
    card.className = item.found === false ? "card miss" : "card";
    const body = document.createElement("div");
    const meta = document.createElement("div");
    meta.className = "meta";
    if (item.found !== false) {
      const tier = evidenceButton(item.tier_label, item.tier === "review");
      tier.addEventListener("click", (event) => openEvidence(event, item, "tier"));
      meta.append(tier);
    }
    const kind = evidenceButton(item.transform_label, false);
    kind.addEventListener("click", (event) => openEvidence(event, item, "transform"));
    meta.append(kind);
    const title = document.createElement("div");
    title.textContent = `${item.filename_a}  ↔  ${item.filename_b}`;
    body.append(meta, title);
    if (item.found === false) {
      const note = document.createElement("p");
      note.textContent = "左右翻转和上下翻转都比较过了，没有足够稳定的镜像重复区域，所以没有红框。";
      body.append(note);
      card.append(body);
      return card;
    }
    const img = document.createElement("img");
    img.alt = "红框对照";
    img.src = item.overview;
    const ratios = document.createElement("p");
    ratios.textContent = `图一 ${percent(item.ratio_a)} · 图二 ${percent(item.ratio_b)}`;
    body.append(ratios);
    card.append(img, body);
    card.addEventListener("click", () => openViewer(item));
    return card;
}

function evidenceButton(text, review) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = review ? "tag review" : "tag";
  button.textContent = text;
  return button;
}

function openEvidence(event, item, kind) {
  event.stopPropagation();
  const dialog = document.querySelector("#explain");
  const lines = kind === "tier" ? tierLines(item) : transformLines(item);
  document.querySelector("#explain-title").textContent = lines.title;
  const body = document.querySelector("#explain-body");
  body.replaceChildren();
  lines.paragraphs.forEach((text) => {
    const paragraph = document.createElement("p");
    paragraph.textContent = text;
    body.append(paragraph);
  });
  dialog.showModal();
}

function matchNumbers(item) {
  const metrics = item.metrics || {};
  return {
    inliers: Number(metrics.inliers || 0),
    deviation: Number(metrics.reproj_median_px || 0),
    kept: Number(metrics.inlier_ratio || 0),
    scale: Number(metrics.scale || 1),
    angle: Number(metrics.angle || 0),
  };
}

function formatAngle(angle) {
  return Math.abs(angle) < 0.05 ? "0.0" : angle.toFixed(1);
}

function tierLines(item) {
  if (item.transform === "identity") {
    return {
      title: item.tier_label,
      paragraphs: [
        "高一致性在这里表示两个文件的内容一致，或校正方向后的像素一致。",
        "没有做特征点匹配，所以没有内点数和偏差。整张图都算重复。",
      ],
    };
  }
  const numbers = matchNumbers(item);
  const bent = item.transform === "nonrigid" || item.transform === "mirror_nonrigid";
  const verdict = item.tier === "high"
    ? `这次达到了高一致性：内点 ${numbers.inliers} 个，不少于 30 个；偏差中位数 ${numbers.deviation.toFixed(2)} 像素，不超过 3 个检测图像素。`
    : `这次标成待核对：内点 ${numbers.inliers} 个，偏差中位数 ${numbers.deviation.toFixed(2)} 像素。要标成高一致性，需要同时达到至少 30 个内点，并且偏差中位数不超过 3 像素。`;
  return {
    title: item.tier_label,
    paragraphs: [
      "这个标签只评价匹配稳不稳，不是相似概率。",
      bent
        ? "程序用一部分对应点拟合局部拉伸，再用没参与拟合的点检查。偏差中位数是这些检查点的误差。"
        : "程序找出两张图上互相对应的特征点，再用同一套平移、旋转和缩放去套。能套上的点叫内点。",
      verdict,
      bent
        ? `参与这次形变拟合和检查的点有 ${numbers.inliers} 个。`
        : `初步筛出的对应点里，有 ${percent(numbers.kept)} 能同时满足这一套几何关系。`,
    ],
  };
}

function transformLines(item) {
  if (item.found === false) {
    return {
      title: item.transform_label,
      paragraphs: [
        "镜像比较已经跑过，没有被相似变换的结果跳过。",
        "程序把图二左右翻转一次、上下翻转一次，分别和图一的特征点做匹配。",
        "两次都没有攒够稳定内点，所以这一行不画红框。",
      ],
    };
  }
  const ratioText = `按这套关系圈出的重复区域，占图一 ${percent(item.ratio_a)}，占图二 ${percent(item.ratio_b)}。`;
  if (item.transform === "identity") {
    return {
      title: item.transform_label,
      paragraphs: [
        "完全相同表示两张图的内容一致，或校正方向后的像素一致。",
        "不需要估计平移、旋转或缩放。",
        ratioText,
      ],
    };
  }
  const numbers = matchNumbers(item);
  if (item.transform === "mirror" || item.transform === "mirror_nonrigid") {
    const direction = item.mirror === "vertical" ? "上下翻转" : "左右翻转";
    const extra = item.transform === "mirror_nonrigid"
      ? "翻转之后，剩余差别不能用一套缩放和旋转解释，所以又做了局部拉伸。"
      : "翻转之后，剩余差别可以用平移、旋转和均匀缩放对齐。";
    return {
      title: item.transform_label,
      paragraphs: [
        `镜像表示把图二${direction}之后，才能和图像一对上。红框画在没有翻转的原图上。`,
        extra,
        `这套关系来自 ${numbers.inliers} 个内点。翻转后再对齐，偏差中位数是 ${numbers.deviation.toFixed(2)} 像素，缩放 ${numbers.scale.toFixed(2)} 倍，旋转约 ${formatAngle(numbers.angle)}°。`,
        ratioText,
      ],
    };
  }
  if (item.transform === "nonrigid") {
    return {
      title: item.transform_label,
      paragraphs: [
        "非刚性形变表示重复区域有局部拉伸或弯曲，一套平移、旋转和均匀缩放套不回去。",
        `这次用 ${numbers.inliers} 个对应点做薄板样条。留出一部分点做检查，偏差中位数是 ${numbers.deviation.toFixed(2)} 像素。`,
        "配准预览是校正后的图，不是原图。",
        ratioText,
      ],
    };
  }
  return {
    title: item.transform_label,
    paragraphs: [
      "相似表示两张图的重复区域可以用平移、旋转和均匀缩放对齐。它不是一个相似度分数，也不包括镜像翻转或局部拉伸。",
      `这次估计出的关系是：图二相对图一缩放 ${numbers.scale.toFixed(2)} 倍，旋转约 ${formatAngle(numbers.angle)}°。`,
      `这套关系来自 ${numbers.inliers} 个内点，套回去的偏差中位数是 ${numbers.deviation.toFixed(2)} 像素。`,
      ratioText,
    ],
  };
}

function openViewer(item) {
  const body = document.querySelector("#viewer-body");
  body.replaceChildren();
  const overview = document.createElement("img");
  overview.alt = "全图对照";
  overview.src = item.overview;
  const crop = document.createElement("img");
  crop.alt = "局部对照";
  crop.src = item.crop;
  body.append(overview, crop);
  if (item.aligned) {
    const aligned = document.createElement("img");
    aligned.alt = "配准预览，非原图";
    aligned.src = item.aligned;
    const note = document.createElement("p");
    note.textContent = "下一张是配准预览，不是原图。";
    body.append(note, aligned);
  }
  const link = document.createElement("a");
  link.href = `${item.overview}?disposition=attachment`;
  link.textContent = "下载此对照图";
  body.append(link);
  viewer.showModal();
}

function percent(value) {
  return `${(value * 100).toFixed(2)}%`;
}

tick();
