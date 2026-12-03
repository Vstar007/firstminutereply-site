// =============================================================
// FirstMinuteReply — site script (no dependencies, no build step)
// =============================================================

// -----------------------------------------------------------------
// EDIT ME: LeadLock S1 (Website Intake) webhook and this site's client_id
// from the Airtable Clients table. See automation/leadlock/SETUP.md.
// The webhook URL is public by design: S1 verifies the Turnstile token,
// the client_id and the phone number before anything is sent or billed.
// -----------------------------------------------------------------
const WEBHOOK_URL = "https://hook.us2.make.com/npwygi7go25zo7ju5asfbq3bm8f5rfc9";
const CLIENT_ID = "firstminutereply";

document.addEventListener("DOMContentLoaded", () => {
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------------------------------------------------------
     Sticky nav: shrink + shadow after scrolling past hero top
  --------------------------------------------------------- */
  const header = document.getElementById("siteHeader");
  const onScroll = () => {
    header.classList.toggle("is-scrolled", window.scrollY > 24);
  };
  onScroll();
  window.addEventListener("scroll", onScroll, { passive: true });

  /* ---------------------------------------------------------
     Mobile menu toggle
  --------------------------------------------------------- */
  const navToggle = document.getElementById("navToggle");
  const mobileMenu = document.getElementById("mobileMenu");

  navToggle.addEventListener("click", () => {
    const isOpen = navToggle.getAttribute("aria-expanded") === "true";
    navToggle.setAttribute("aria-expanded", String(!isOpen));
    mobileMenu.hidden = isOpen;
  });

  mobileMenu.querySelectorAll("a").forEach((link) => {
    link.addEventListener("click", () => {
      navToggle.setAttribute("aria-expanded", "false");
      mobileMenu.hidden = true;
    });
  });

  /* ---------------------------------------------------------
     Photo placeholders: if an image fails to load (because the
     real file hasn't been dropped in yet), show a labeled
     placeholder box instead of a broken image icon.
  --------------------------------------------------------- */
  const markIfBroken = (img) => {
    if (img.complete && img.naturalWidth === 0) {
      img.closest(".photo").classList.add("photo--empty");
    }
  };
  document.querySelectorAll(".photo img").forEach((img) => {
    markIfBroken(img); // catches images that already failed before this ran
    img.addEventListener("error", () => markIfBroken(img));
  });

  /* ---------------------------------------------------------
     Scroll reveal (respects prefers-reduced-motion)
  --------------------------------------------------------- */
  const revealTargets = document.querySelectorAll(".reveal");
  if (!reduceMotion && "IntersectionObserver" in window) {
    const revealObserver = new IntersectionObserver(
      (entries, observer) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.12, rootMargin: "0px 0px -60px 0px" }
    );
    revealTargets.forEach((el) => revealObserver.observe(el));
  } else {
    revealTargets.forEach((el) => el.classList.add("is-visible"));
  }

  /* ---------------------------------------------------------
     Animated counters (The Math section)
  --------------------------------------------------------- */
  const counters = document.querySelectorAll("[data-counter]");
  const animateCounter = (el) => {
    const target = parseFloat(el.dataset.target || "0");
    const prefix = el.dataset.prefix || "";
    const suffix = el.dataset.suffix || "";

    if (reduceMotion) {
      el.textContent = prefix + target.toLocaleString() + suffix;
      return;
    }

    const duration = 1400;
    const start = performance.now();

    const tick = (now) => {
      const progress = Math.min((now - start) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      const value = Math.round(target * eased);
      el.textContent = prefix + value.toLocaleString() + suffix;
      if (progress < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };

  if (counters.length && "IntersectionObserver" in window) {
    const counterObserver = new IntersectionObserver(
      (entries, observer) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            animateCounter(entry.target);
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.6 }
    );
    counters.forEach((el) => counterObserver.observe(el));
  } else {
    counters.forEach(animateCounter);
  }

  /* ---------------------------------------------------------
     FAQ accordion
  --------------------------------------------------------- */
  document.querySelectorAll(".faq-question").forEach((btn) => {
    const answer = document.getElementById(btn.getAttribute("aria-controls"));

    btn.addEventListener("click", () => {
      const isOpen = btn.getAttribute("aria-expanded") === "true";

      // Close any other open item (single-open accordion)
      document.querySelectorAll(".faq-question[aria-expanded='true']").forEach((openBtn) => {
        if (openBtn !== btn) {
          openBtn.setAttribute("aria-expanded", "false");
          const openAnswer = document.getElementById(openBtn.getAttribute("aria-controls"));
          openAnswer.style.maxHeight = null;
        }
      });

      btn.setAttribute("aria-expanded", String(!isOpen));
      answer.style.maxHeight = isOpen ? null : answer.scrollHeight + "px";
    });
  });

  /* ---------------------------------------------------------
     Contact form -> Make.com webhook
  --------------------------------------------------------- */
  const form = document.getElementById("contactForm");
  const submitBtn = document.getElementById("contactSubmit");
  const successMsg = document.getElementById("formSuccess");
  const errorMsg = document.getElementById("formError");
  const defaultErrorText = errorMsg.textContent;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();

    successMsg.classList.remove("is-visible");
    errorMsg.classList.remove("is-visible");
    errorMsg.textContent = defaultErrorText;

    // Honeypot: bots fill hidden fields, real users never see them.
    const honeypot = form.querySelector("#companyWebsite");
    if (honeypot && honeypot.value.trim() !== "") {
      form.reset();
      successMsg.classList.add("is-visible");
      return;
    }

    if (!form.checkValidity()) {
      form.reportValidity();
      return;
    }

    const tokenField = form.querySelector("[name='cf-turnstile-response']");
    const turnstileToken = tokenField ? tokenField.value : "";
    if (!turnstileToken) {
      errorMsg.textContent = "Please complete the quick “I’m human” check above the button, then submit again.";
      errorMsg.classList.add("is-visible");
      return;
    }

    const params = new URLSearchParams(window.location.search);
    const consentText = document.getElementById("consentText");

    const payload = {
      client_id: CLIENT_ID,
      name: form.name.value.trim(),
      email: form.email.value.trim(),
      phone: form.phone.value.trim(),
      zip: form.zip ? form.zip.value.trim() : "",
      service: form.service.value,
      message: form.message.value.trim(),
      business: form.business.value.trim(),
      consent: form.consent.checked,
      consent_text: consentText ? consentText.textContent.trim() : "",
      campaign: params.get("utm_campaign") || params.get("utm_source") || "",
      companyWebsite: honeypot ? honeypot.value : "",
      turnstile_token: turnstileToken,
    };

    submitBtn.disabled = true;
    submitBtn.textContent = "Sending…";

    try {
      const response = await fetch(WEBHOOK_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (response.ok) {
        form.reset();
        successMsg.classList.add("is-visible");
        successMsg.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "nearest" });
      } else {
        errorMsg.classList.add("is-visible");
      }
    } catch (err) {
      errorMsg.classList.add("is-visible");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Get a Free Consultation";
      // A Turnstile token works once; get a fresh one for any retry.
      if (window.turnstile) window.turnstile.reset("#turnstileWidget");
    }
  });

  /* ---------------------------------------------------------
     Footer year
  --------------------------------------------------------- */
  const yearEl = document.getElementById("footerYear");
  if (yearEl) yearEl.textContent = new Date().getFullYear();
});
