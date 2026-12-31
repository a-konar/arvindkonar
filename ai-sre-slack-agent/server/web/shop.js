const $ = (id) => document.getElementById(id);
const yen = (n) => "¥" + n.toLocaleString("en");
const basket = {};   // toy id -> how many
const MOST = 20;     // of one toy, same limit as the server
let toys = [];
let paying = false;

function make(tag, props = {}, ...children) {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children);
  return el;
}

function picture(toy, alt = "") {
  return make("img", { src: `/toys/${toy.id}.svg`, alt });
}

function say(text, mood = "") {
  $("message").textContent = text;
  $("basket").className = mood;
}

function change(toy, by) {
  if (paying) return;
  basket[toy.id] = Math.min(MOST, (basket[toy.id] || 0) + by);
  if (basket[toy.id] < 1) delete basket[toy.id];
  say(by > 0 ? `${toy.name} is in your basket.` : `Took out one ${toy.name}.`);
  drawBasket();
}

function drawBasket() {
  const chosen = toys.filter((toy) => basket[toy.id]);
  const total = chosen.reduce((sum, toy) => sum + toy.price * basket[toy.id], 0);
  $("items").replaceChildren(...chosen.map((toy) => {
    const button = make("button", { title: `Take out one ${toy.name}`, onclick: () => change(toy, -1) },
      picture(toy), make("b", { textContent: basket[toy.id] }));
    button.setAttribute("aria-label", `Take out one ${toy.name}, ${basket[toy.id]} in basket`);
    button.style.setProperty("--color", toy.color);
    return make("li", {}, button);
  }));
  $("pay").disabled = paying || !total;
  $("pay").textContent = paying ? "Paying..." : total ? `Pay ${yen(total)}` : "Pay";
}

async function pay() {
  paying = true;
  say("Asking the payment company...");
  drawBasket();
  try {
    const response = await fetch("/checkout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: basket }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    Object.keys(basket).forEach((id) => delete basket[id]);
    say(`Thank you! Order ${result.order} is paid: ${yen(result.total)}.`, "paid");
  } catch (error) {
    const why = error instanceof TypeError ? "The shop isn't answering." : error.message;
    say(`${why} Your toys are still in the basket, so you can try again.`, "failed");
  }
  paying = false;
  drawBasket();
}

async function open() {
  try {
    toys = await (await fetch("/api/toys")).json();
  } catch {
    return say("The shop isn't answering. Reload the page to try again.", "failed");
  }
  $("shelf").append(...toys.map((toy) => {
    const add = make("button", { textContent: "Add", onclick: () => change(toy, 1) });
    add.setAttribute("aria-label", `Add ${toy.name} to basket`);
    const card = make("article", { className: "toy" },
      picture(toy, toy.name),
      make("h2", { textContent: toy.name }),
      make("span", { textContent: toy.japanese, lang: "ja" }),
      make("p", { textContent: toy.about }),
      make("div", { className: "buy" }, make("span", { className: "price", textContent: yen(toy.price) }), add));
    card.style.setProperty("--color", toy.color);
    return card;
  }));
}

$("pay").onclick = pay;
open();
