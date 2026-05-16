import React, { useEffect, useRef, useState, useCallback } from 'react';
import { useNavigate, Link as RouterLink } from 'react-router-dom';
import styles from './LandingPage.module.css';
import img2 from './im-2.jpg';
import img3 from './im-3.jpg';
import img4 from './im-4.jpg';
import img1 from './im-1.webp';

/* ─────────────────────────────────────────────
   DATA
───────────────────────────────────────────── */

const painTags = [
  "Burnout", "Loneliness", "Anxiety", "Grief", "Relationships",
  "Work Stress", "Identity", "Parenting", "Breakups", "Sleep",
  "Depression", "Financial Pressure", "Trauma", "Caregiving", "Motivation",
  "Body Image", "Family Drama", "Health Scares", "Isolation", "Self-doubt",
];

const testimonials = [
  {
    quote: "I couldn't bring myself to call anyone. I typed three words and someone just got it. I forgot what that felt like.",
    time: "2:47 AM",
    tag: "Loneliness",
    initials: "MK",
    wait: "Matched in 90s",
  },
  {
    quote: "This isn't therapy. It's better than therapy for what I needed in that moment. Someone who actually lived it.",
    time: "Lunch break",
    tag: "Work Stress",
    initials: "RA",
    wait: "Matched in 2m",
  },
  {
    quote: "I was embarrassed to even type it. By the end I felt like I could breathe again. No judgment. Just presence.",
    time: "After a hard week",
    tag: "Anxiety",
    initials: "SJ",
    wait: "Matched in 75s",
  },
  {
    quote: "The resource that appeared mid-conversation was exactly what I'd been searching for for months.",
    time: "11:12 PM",
    tag: "Grief",
    initials: "TN",
    wait: "Matched in 3m",
  },
];

const stats = [
  { num: 36,  suffix: '%', label: 'Drop in depression scores', sub: 'after a single session' },
  { num: 33,  suffix: '%', label: 'Anxiety reduction', sub: 'measured in outcomes studies' },
  { num: 68,  suffix: '%', label: 'Rise in optimism', sub: 'immediately post-conversation' },
  { num: 94,  suffix: '%', label: 'Said they felt better', sub: 'regardless of what they shared' },
];

const howSteps = [
  {
    num: '01',
    title: 'Type a few words',
    body: "No forms. No intake. No commitment. Just what's on your mind right now. Our system reads the emotional context, not just keywords.",
    micro: '30 seconds',
  },
  {
    num: '02',
    title: 'We find your person',
    body: "Matched to peers who've actually lived something similar. Not by demographics — by experience. The difference is everything.",
    micro: 'Under 2 minutes',
  },
  {
    num: '03',
    title: 'A real conversation, guided',
    body: "A trained moderator holds the space. Resources appear in real time, exactly when they're relevant. Never tacked on at the end.",
    micro: 'You stay in control',
  },
  {
    num: '04',
    title: 'You leave carrying less',
    body: 'Coping tools, follow-up support, optional referrals — woven into the conversation itself. The first one is always free.',
    micro: 'No card needed',
  },
];

const features = [
  {
    icon: '◎',
    title: 'Matched by lived experience',
    body: 'Not demographics. Not availability. AI that reads emotional context and connects you to someone who has genuinely been where you are.',
    featured: true,
  },
  {
    icon: '◈',
    title: 'Resources that find you',
    body: 'Relevant tools surface mid-conversation, naturally. No searching, no menus, no homework.',
    featured: false,
  },
  {
    icon: '◉',
    title: 'Clinically held space',
    body: 'Every session has a trained moderator. Safe, guided, never left to drift.',
    featured: false,
  },
  {
    icon: '◍',
    title: 'All of it counts',
    body: "Venting, humor, grief, fear. All of it belongs here. This isn't just for clinical problems.",
    featured: false,
  },
  {
    icon: '◆',
    title: 'Your private journal',
    body: 'Process between sessions. Encrypted, yours alone, never sold or analyzed.',
    featured: false,
  },
  {
    icon: '◇',
    title: 'No cliff edges',
    body: "Crisis pathways built in. You're never left without a clear, caring next step.",
    featured: false,
  },
];

const servePoints = [
  {
    title: 'Employers and EAPs',
    body: "Your team actually uses this because it doesn't feel like HR. Reduce burnout before it becomes attrition.",
  },
  {
    title: 'Hospitals and Health Systems',
    body: 'Scale behavioral health reach without scaling headcount. Clinical guardrails included.',
  },
  {
    title: 'Universities and Students',
    body: 'Bridge the gap between waiting lists and crisis. Something that works at 11pm on a Tuesday.',
  },
  {
    title: 'Military and Veterans',
    body: "Peers who served understand what civilian therapists often can't. That gap matters enormously.",
  },
];

const activityFeed = [
  "Someone in London just started a conversation about work pressure",
  "A peer in Texas shared their story about anxiety for the first time",
  "A match was made in 87 seconds — grief support",
  "Someone just typed their first message after 3 weeks of hesitation",
  "A peer counselor in Toronto completed their 12th session today",
  "Someone in Washington: 'I didn't expect to cry. It helped.'",
  "A new match: burnout + career uncertainty — 2 min wait",
  "A conversation about loneliness just ended. 'I feel seen.'",
];

/* ─────────────────────────────────────────────
   HOOKS
───────────────────────────────────────────── */

function useCountUp(target: number, duration = 1800) {
  const [count, setCount] = useState(0);
  const ref = useRef<HTMLElement | null>(null);
  const started = useRef(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && !started.current) {
          started.current = true;
          const start = performance.now();
          const tick = (now: number) => {
            const p = Math.min((now - start) / duration, 1);
            const ease = 1 - Math.pow(1 - p, 3);
            setCount(Math.round(ease * target));
            if (p < 1) requestAnimationFrame(tick);
          };
          requestAnimationFrame(tick);
        }
      },
      { threshold: 0.3 }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [target, duration]);

  return { count, ref };
}

const heroLines = [
  "you don't need to explain why it hurts",
  "you've been carrying this alone long enough",
  "someone out there has been exactly here",
  "one conversation can shift everything",
];

function useTypingCycle(lines: string[], typingSpeed = 42, pauseDuration = 2800, deletingSpeed = 22) {
  const [displayed, setDisplayed] = useState('');
  const [lineIndex, setLineIndex] = useState(0);
  const [phase, setPhase] = useState<'typing' | 'pause' | 'deleting'>('typing');
  const [charIndex, setCharIndex] = useState(0);

  useEffect(() => {
    let timeout: ReturnType<typeof setTimeout>;
    const current = lines[lineIndex];

    if (phase === 'typing') {
      if (charIndex < current.length) {
        timeout = setTimeout(() => {
          setDisplayed(current.slice(0, charIndex + 1));
          setCharIndex(c => c + 1);
        }, typingSpeed + Math.random() * 18);
      } else {
        timeout = setTimeout(() => setPhase('pause'), pauseDuration);
      }
    } else if (phase === 'pause') {
      timeout = setTimeout(() => setPhase('deleting'), 200);
    } else {
      if (charIndex > 0) {
        timeout = setTimeout(() => {
          setDisplayed(current.slice(0, charIndex - 1));
          setCharIndex(c => c - 1);
        }, deletingSpeed);
      } else {
        setLineIndex(i => (i + 1) % lines.length);
        setPhase('typing');
      }
    }
    return () => clearTimeout(timeout);
  }, [phase, charIndex, lineIndex, lines, typingSpeed, pauseDuration, deletingSpeed]);

  return displayed;
}

/* ─────────────────────────────────────────────
   STAT CARD
───────────────────────────────────────────── */
function StatCard({ stat, delay }: { stat: typeof stats[number]; delay: number }) {
  const { count, ref } = useCountUp(stat.num);
  const revealRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = revealRef.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => { if (entry.isIntersecting) el.classList.add(styles.visible); },
      { threshold: 0.1, rootMargin: '0px 0px -40px 0px' }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <div
      className={`${styles.statCard} ${styles.reveal}`}
      ref={(el) => {
        revealRef.current = el;
        (ref as React.MutableRefObject<HTMLElement | null>).current = el;
      }}
      style={{ transitionDelay: `${delay}s` }}
    >
      <div className={styles.statNum}>{count}{stat.suffix}</div>
      <div className={styles.statLabel}>{stat.label}</div>
      <div className={styles.statSub}>{stat.sub}</div>
    </div>
  );
}

/* ─────────────────────────────────────────────
   ACTIVITY TOAST
───────────────────────────────────────────── */
function ActivityToast() {
  const [current, setCurrent] = useState(0);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const firstTimer = setTimeout(() => setVisible(true), 4000);
    const cycle = setInterval(() => {
      setVisible(false);
      setTimeout(() => {
        setCurrent(i => (i + 1) % activityFeed.length);
        setVisible(true);
      }, 600);
    }, 7000);
    return () => { clearTimeout(firstTimer); clearInterval(cycle); };
  }, []);

  return (
    <div className={`${styles.activityToast} ${visible ? styles.activityToastVisible : ''}`}>
      <span className={styles.activityDot} />
      <span className={styles.activityText}>{activityFeed[current]}</span>
    </div>
  );
}

/* ─────────────────────────────────────────────
   PEER STRIP
───────────────────────────────────────────── */
const peerAvatars = ['MK','RA','SJ','TN','OA','BN','KW','DL'];

function PeerStrip({ onCta }: { onCta: () => void }) {
  const [available, setAvailable] = useState(peerAvatars.length);

  useEffect(() => {
    const id = setInterval(() => {
      setAvailable(n => {
        const delta = Math.floor(Math.random() * 3) - 1;
        return Math.max(5, Math.min(peerAvatars.length, n + delta));
      });
    }, 5000);
    return () => clearInterval(id);
  }, []);

  return (
    <div className={styles.peerStrip}>
      <div className={styles.peerAvatars}>
        {peerAvatars.slice(0, available).map((init, i) => (
          <div
            key={init}
            className={styles.peerAvatar}
            style={{ transitionDelay: `${i * 0.06}s` }}
          >
            {init}
          </div>
        ))}
        {available < peerAvatars.length && (
          <div className={styles.peerAvatar} style={{ opacity: 0.35 }}>…</div>
        )}
      </div>
      <div className={styles.peerStripText}>
        <span className={styles.peerCount}>{available} peer counselors</span> available right now
      </div>
      <button onClick={onCta} className={styles.peerStripBtn}>
        Get matched
      </button>
    </div>
  );
}

/* ─────────────────────────────────────────────
   MAIN COMPONENT
───────────────────────────────────────────── */

export default function LandingPage() {
  const navigate = useNavigate();
  const [navScrolled, setNavScrolled] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [liveCount, setLiveCount] = useState(() => Math.floor(Math.random() * 180) + 240);
  const revealRefs = useRef<(HTMLElement | null)[]>([]);
  const typedLine = useTypingCycle(heroLines, 95, 7000, 22);

  useEffect(() => { window.scrollTo(0, 0); }, []);

  useEffect(() => {
    const id = setInterval(() => {
      setLiveCount(c => Math.max(200, Math.min(450, c + Math.floor(Math.random() * 7) - 3)));
    }, 3500);
    return () => clearInterval(id);
  }, []);

  const handleTalkToSomeone = () => navigate('/signup');
  const handleSignIn = () => navigate('/login');
  const handleCareers = () => navigate('/signup?role=peer');

  useEffect(() => {
    const onScroll = () => setNavScrolled(window.scrollY > 50);
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    const observer = new IntersectionObserver(
      entries => entries.forEach(e => { if (e.isIntersecting) e.target.classList.add(styles.visible); }),
      { threshold: 0.08, rootMargin: '0px 0px -50px 0px' }
    );
    revealRefs.current.forEach(el => { if (el) observer.observe(el); });
    return () => observer.disconnect();
  }, []);

  const r = useCallback((el: HTMLElement | null) => {
    if (el && !revealRefs.current.includes(el)) revealRefs.current.push(el);
  }, []);

  return (
    <div className={styles.page}>

      <ActivityToast />

      {/* ── NAV ── */}
      <nav className={`${styles.nav} ${navScrolled ? styles.navScrolled : ''}`}>
        <RouterLink to="/" className={styles.logo}>
          em<span className={styles.logoAccent}>o</span>via
          <span className={styles.logoHealth}>.health</span>
        </RouterLink>

        <div className={styles.navLivePill}>
          <span className={styles.navLiveDot} />
          {liveCount} conversations happening now
        </div>

        <ul className={styles.navLinks}>
          <li><a href="#how">How it works</a></li>
          <li><a href="#evidence">Evidence</a></li>
          <li><a href="#for">Who we serve</a></li>
          <li>
            <button onClick={handleTalkToSomeone} className={styles.navCta}>
              Talk to someone
            </button>
          </li>
          <li>
            <button onClick={handleSignIn} className={styles.navSignIn}>Sign in</button>
          </li>
        </ul>

        <button
          className={styles.mobileMenuBtn}
          onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
          aria-label="Toggle menu"
        >
          <span className={`${styles.menuBar} ${mobileMenuOpen ? styles.menuBarOpen1 : ''}`} />
          <span className={`${styles.menuBar} ${mobileMenuOpen ? styles.menuBarOpen2 : ''}`} />
          <span className={`${styles.menuBar} ${mobileMenuOpen ? styles.menuBarOpen3 : ''}`} />
        </button>

        {mobileMenuOpen && (
          <div className={styles.mobileMenu}>
            <a href="#how" onClick={() => setMobileMenuOpen(false)}>How it works</a>
            <a href="#evidence" onClick={() => setMobileMenuOpen(false)}>Evidence</a>
            <a href="#for" onClick={() => setMobileMenuOpen(false)}>Who we serve</a>
            <button onClick={() => { handleTalkToSomeone(); setMobileMenuOpen(false); }} className={styles.mobileMenuCta}>
              Talk to someone — it's free
            </button>
            <button onClick={() => { handleSignIn(); setMobileMenuOpen(false); }} className={styles.mobileMenuSignIn}>
              Sign in
            </button>
          </div>
        )}
      </nav>

      {/* ── HERO ── */}
      <section className={styles.hero} id="hero">
        <div className={styles.heroOrb1} />
        <div className={styles.heroOrb2} />
        <div className={styles.heroOrb3} />

        <div className={styles.heroInner}>
          <div className={styles.heroEyebrow}>
            <span className={styles.eyebrowDot} />
            Every hour you carry this alone costs more than one conversation would
          </div>

          <h1 className={styles.heroTitle}>
            <span style={{ display: 'block', width: '100%' }}>
              <span className={styles.heroTitleTyped}>{typedLine}</span>
              <span className={styles.heroCursor} aria-hidden="true">|</span>
            </span>
          </h1>

          <p className={styles.heroSubtitle}>
            Emovia connects you — in minutes — to a peer who has been exactly where
            you are right now. Not a chatbot. A person who genuinely gets it.
            Your first conversation is <strong>completely free.</strong>
          </p>

          <PeerStrip onCta={handleTalkToSomeone} />

          <div className={styles.heroCtas}>
            <button onClick={handleTalkToSomeone} className={styles.btnPrimary}>
              Talk to someone now
              <span className={styles.btnSubtext}>Free · No signup · Ready in 2 minutes</span>
            </button>
          </div>

          <div className={styles.heroReassurance}>
            <span className={styles.reassureItem}><span className={styles.reassureCheck}>✓</span> Anonymous by default</span>
            <span className={styles.reassureItem}><span className={styles.reassureCheck}>✓</span> No credit card</span>
            <span className={styles.reassureItem}><span className={styles.reassureCheck}>✓</span> HIPAA compliant</span>
          </div>

          <div className={styles.heroStats}>
            <div className={styles.heroStat}>
              <div className={styles.heroStatNum}>94%</div>
              <div className={styles.heroStatLabel}>felt better after one session</div>
            </div>
            <div className={styles.heroStat}>
              <div className={styles.heroStatNum}>3M+</div>
              <div className={styles.heroStatLabel}>conversations supported</div>
            </div>
            <div className={styles.heroStat}>
              <div className={styles.heroStatNum}>2 min</div>
              <div className={styles.heroStatLabel}>average match time</div>
            </div>
          </div>
        </div>
      </section>

      {/* TICKER */}
      <div className={styles.ticker} aria-hidden="true">
        <span className={styles.tickerLabel}>People talk to us about</span>
        <div className={styles.tickerTrack}>
          {[...painTags, ...painTags].map((s, i) => (
            <span key={i} className={styles.tickerItem}>{s}</span>
          ))}
        </div>
      </div>

      {/* ── PAIN SECTION ── */}
      <section className={`${styles.section} ${styles.painSection}`}>
        <div className={styles.sectionInner}>
          <div className={styles.painGrid}>
            <div className={`${styles.painImageWrap} ${styles.reveal}`} ref={r}>
              <img src={img2} alt="Finding understanding" className={styles.painImage} />
              <div className={styles.painImageOverlay} />
              <div className={styles.painQuoteFloat}>
                <div className={styles.painQuoteMark}>&ldquo;</div>
                <p>I forgot what it felt like to be truly understood.</p>
                <span>Anonymous · 2:47 AM</span>
              </div>
            </div>

            <div className={`${styles.painContent} ${styles.reveal}`} ref={r} style={{ transitionDelay: '0.12s' }}>
              <div className={styles.sectionLabel}>What we know</div>
              <h2 className={styles.sectionTitle}>
                You've tried to explain it.<br />
                And felt like{' '}
                <span className={styles.sectionTitleEmphasis}>no one quite got it.</span>
              </h2>
              <p className={styles.sectionText}>
                Not because the people around you don't care. But there's a difference
                between being heard and being understood by someone who has actually been there.
              </p>
              <p className={styles.sectionText} style={{ marginTop: '1rem' }}>
                That gap — between care and true understanding — is what Emovia closes.
                Real people. Matched by lived experience. Available the moment it matters.
              </p>
              <div className={`${styles.lossFrame} ${styles.reveal}`} ref={r} style={{ transitionDelay: '0.22s' }}>
                <div className={styles.lossFrameIcon}>↓</div>
                <p>
                  Unprocessed emotional pain doesn't fade on its own — it compounds.
                  Every week of silence adds weight. One conversation can break the cycle.
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── EVIDENCE STATS ── */}
      <div className={styles.statsBand} id="evidence">
        <div className={styles.statsBandInner}>
          <div className={`${styles.statsBandHeading} ${styles.reveal}`} ref={r}>
            <div className={styles.sectionLabel}>The evidence</div>
            <h2 className={styles.statsBandTitle}>
              One conversation.<br />Measurable change.
            </h2>
          </div>
          <div className={styles.statsGrid}>
            {stats.map((s, i) => (
              <StatCard key={i} stat={s} delay={i * 0.1} />
            ))}
          </div>
        </div>
      </div>

      {/* ── HOW IT WORKS ── */}
      <section className={`${styles.section} ${styles.howSection}`} id="how">
        <div className={styles.sectionInner}>
          <div className={`${styles.howHeader} ${styles.reveal}`} ref={r}>
            <div className={styles.sectionLabel}>How it works</div>
            <h2 className={styles.sectionTitle}>
              From <span className={styles.sectionTitleEmphasis}>silence</span> to understood,<br />
              in the time it takes to make tea
            </h2>
          </div>

          <div className={styles.howGrid}>
            <div className={styles.howSteps}>
              {howSteps.map((step, i) => (
                <div
                  key={i}
                  className={`${styles.howStep} ${styles.howStepActive} ${styles.reveal}`}
                  ref={r}
                  style={{ transitionDelay: `${i * 0.1}s` }}
                >
                  <div className={styles.howStepNum}>{step.num}</div>
                  <div className={styles.howStepContent}>
                    <div className={styles.howStepHeader}>
                      <h3>{step.title}</h3>
                      <span className={styles.howMicro}>{step.micro}</span>
                    </div>
                    <p>{step.body}</p>
                  </div>
                </div>
              ))}
            </div>

            <div className={`${styles.howVisual} ${styles.reveal}`} ref={r} style={{ transitionDelay: '0.2s' }}>
              <div className={styles.howImageWrap}>
                <img src={img3} alt="How Emovia works" />
                <div className={styles.howImageTint} />
              </div>
              <button onClick={handleTalkToSomeone} className={`${styles.btnPrimary} ${styles.howCta}`}>
                Start your first conversation
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* ── FEATURES ── */}
      <section className={`${styles.section} ${styles.featuresSection}`} id="why">
        <div className={styles.sectionInner}>
          <div className={`${styles.featuresHeader} ${styles.reveal}`} ref={r}>
            <div className={styles.sectionLabel}>Why it works</div>
            <h2 className={styles.sectionTitle}>
              Other platforms solve for liability.<br />
              <span className={styles.sectionTitleEmphasis}>We solve for you.</span>
            </h2>
            <p className={styles.sectionText}>
              The person at 2am doesn't need a diagnosis. They need someone who gets it.
              Every feature exists for that moment.
            </p>
          </div>

          <div className={styles.featuresGrid}>
            {features.map((f, i) => (
              <div
                key={i}
                className={`${styles.featureCard} ${f.featured ? styles.featureCardFeatured : ''} ${styles.reveal}`}
                ref={r}
                style={{ transitionDelay: `${i * 0.07}s` }}
              >
                <span className={styles.featureIcon}>{f.icon}</span>
                <h3>{f.title}</h3>
                <p>{f.body}</p>
                {f.featured && <div className={styles.featureBadge}>Core technology</div>}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── TESTIMONIALS ── */}
      <section className={`${styles.section} ${styles.testimonialsSection}`}>
        <div className={styles.sectionInner}>
          <div className={`${styles.testimonialsHeader} ${styles.reveal}`} ref={r}>
            <div className={styles.sectionLabel}>In their own words</div>
            <h2 className={styles.sectionTitle}>
              What people say when<br />
              <span className={styles.sectionTitleEmphasis}>no one's watching</span>
            </h2>
            <p className={styles.sectionText} style={{ margin: '0 auto' }}>
              Unedited. We asked people to describe the moment, not the platform.
            </p>
          </div>

          <div className={styles.testimonialsGrid}>
            {testimonials.map((t, i) => (
              <div
                key={i}
                className={`${styles.testimonialCard} ${styles.reveal}`}
                ref={r}
                style={{ transitionDelay: `${i * 0.1}s` }}
              >
                <div className={styles.testimonialTop}>
                  <div className={styles.testimonialTag}>{t.tag}</div>
                  <div className={styles.testimonialWait}>{t.wait}</div>
                </div>
                <div className={styles.testimonialQuoteMark}>&ldquo;</div>
                <p className={styles.testimonialText}>{t.quote}</p>
                <div className={styles.testimonialAuthor}>
                  <div className={styles.testimonialAvatar}>{t.initials}</div>
                  <div>
                    <div className={styles.testimonialName}>Anonymous</div>
                    <div className={styles.testimonialTime}>{t.time}</div>
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className={`${styles.testimonialFooter} ${styles.reveal}`} ref={r}>
            <p>
              These are 4 of over <strong>12,000 unprompted messages</strong> we've received.
              We publish them anonymously because that's how trust works.
            </p>
          </div>
        </div>
      </section>

      {/* ── VISUAL BREAK ── */}
      <div className={styles.visualBreak}>
        <div className={styles.visualBreakImgWrap}>
          <img src={img4} alt="" className={styles.visualBreakImg} aria-hidden="true" />
          <div className={styles.visualBreakImgFade} />
        </div>
        <div className={styles.visualBreakContent}>
          <blockquote className={styles.pullQuote}>
            &ldquo;The most important conversation you'll have today
            might be with a stranger who has already survived
            exactly what you're going through.&rdquo;
          </blockquote>
          <button onClick={handleTalkToSomeone} className={`${styles.btnPrimary} ${styles.visualBreakCta}`}>
            Find that person now
          </button>
        </div>
      </div>

      {/* ── WHO WE SERVE ── */}
      <section className={`${styles.section} ${styles.enterpriseSection}`} id="for">
        <div className={styles.sectionInner}>
          <div className={styles.enterpriseGrid}>
            <div className={`${styles.enterpriseImageWrap} ${styles.reveal}`} ref={r}>
              <img src={img1} alt="People served by Emovia" className={styles.enterpriseImage} />
              <div className={styles.enterpriseImageOverlay} />
              <div className={styles.enterpriseAccentCard}>
                <div className={styles.enterpriseAccentNum}>{liveCount}</div>
                <div className={styles.enterpriseAccentLabel}>conversations active right now</div>
              </div>
            </div>

            <div>
              <div className={`${styles.sectionLabel} ${styles.reveal}`} ref={r}>Who we serve</div>
              <h2 className={`${styles.sectionTitle} ${styles.reveal}`} ref={r} style={{ transitionDelay: '0.1s' }}>
                Built for those who buy it.<br />
                <span className={styles.sectionTitleEmphasis}>Loved</span> by those who use it.
              </h2>
              <p className={`${styles.sectionText} ${styles.reveal}`} ref={r} style={{ transitionDelay: '0.15s' }}>
                From enterprise EAPs to individual access, Emovia meets people where they are,
                not where the system expects them to be.
              </p>
              <div className={styles.servePoints}>
                {servePoints.map((p, i) => (
                  <div key={i} className={`${styles.servePoint} ${styles.reveal}`} ref={r} style={{ transitionDelay: `${0.1 + i * 0.09}s` }}>
                    <div className={styles.servePointDot} />
                    <p><strong>{p.title}.</strong> {p.body}</p>
                  </div>
                ))}
              </div>
              <div className={`${styles.reveal}`} ref={r} style={{ transitionDelay: '0.5s', marginTop: '2.5rem' }}>
                <button onClick={handleTalkToSomeone} className={styles.btnPrimary}>
                  Get started free
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── FINAL CTA ── */}
      <section className={styles.ctaSection} id="start">
        <div className={styles.ctaGlow} />
        <div className={`${styles.ctaInner} ${styles.reveal}`} ref={r}>
          <div className={styles.sectionLabel}>Ready when you are</div>
          <h2 className={styles.ctaTitle}>
            The conversation you've been<br />
            putting off <em>can happen right now</em>
          </h2>
          <p className={styles.ctaSubtitle}>
            Every day you wait, you carry it alone. Your first conversation is free —
            no account, no card, no commitment. Just a person who gets it.
          </p>
          <button onClick={handleTalkToSomeone} className={`${styles.btnPrimary} ${styles.ctaBtn}`}>
            Talk to someone now
            <span className={styles.btnSubtext}>Free · No signup · Ready in 2 minutes</span>
          </button>
          <div className={styles.ctaTrust}>
            <span>Anonymous by default</span>
            <span className={styles.ctaTrustDot}>·</span>
            <span>HIPAA compliant</span>
            <span className={styles.ctaTrustDot}>·</span>
            <span>No credit card ever</span>
            <span className={styles.ctaTrustDot}>·</span>
            <span>Cancel nothing</span>
          </div>
          <p className={styles.ctaOrgLine}>
            Bringing this to your organization?{' '}
            <a href="mailto:hello@emovia.health" className={styles.ctaOrgLink}>Let's talk</a>
          </p>
          <p className={styles.ctaSignInLine}>
            Already have an account?{' '}
            <button onClick={handleSignIn} className={styles.ctaSignInLink}>Sign in</button>
          </p>
        </div>
      </section>

      {/* ── FOOTER ── */}
      <footer className={styles.footer}>
        <div className={styles.footerInner}>
          <div className={styles.footerTop}>
            <div className={styles.footerBrand}>
              <RouterLink to="/" className={styles.logo}>
                em<span className={styles.logoAccent}>o</span>via
                <span className={styles.logoHealth}>.health</span>
              </RouterLink>
              <p>Emotional support infrastructure for the human condition.</p>
              <div className={styles.footerSocials}>
                <a href="#" className={styles.footerSocial} aria-label="Twitter">𝕏</a>
                <a href="#" className={styles.footerSocial} aria-label="LinkedIn">in</a>
                <a href="#" className={styles.footerSocial} aria-label="Instagram">ig</a>
              </div>
            </div>
            {[
              { heading: 'Platform', links: ['How it Works', 'Evidence', 'Security', 'Pricing'] },
              { heading: 'Who We Serve', links: ['Employers', 'Hospitals', 'Students', 'Veterans', 'Individuals'] },
              { heading: 'Company', links: ['Mission', 'Careers', 'Research', 'Press', 'Contact'] },
            ].map((col, i) => (
              <div key={i} className={styles.footerCol}>
                <h4>{col.heading}</h4>
                <ul>
                  {col.links.map((l, j) => (
                    <li key={j}>
                      {l === 'Careers'
                        ? <button onClick={handleCareers}>{l}</button>
                        : <a href="#">{l}</a>}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>

          <div className={styles.footerBottom}>
            <p>© 2025 Emovia Health. All rights reserved.</p>
            <div className={styles.footerBottomLinks}>
              <RouterLink to="/privacy">Privacy Policy</RouterLink>
              <RouterLink to="/terms">Terms of Service</RouterLink>
              <a href="#">Accessibility</a>
            </div>
            <p className={styles.footerDisclaimer}>
              Emovia is not a crisis line and does not provide diagnosis or treatment.
              If you are in immediate danger, call 988 or your local emergency number.
            </p>
          </div>
        </div>
      </footer>
    </div>
  );
}