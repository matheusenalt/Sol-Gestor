document.addEventListener('alpine:init', () => {
  window.Alpine.data('solDashboard', () => ({
    mobileOpen: false,
    toggle() {
      this.mobileOpen = !this.mobileOpen;
      const nav = this.$el.querySelector('#sideNav');
      const button = this.$el.querySelector('#mobileSideToggle');
      if (nav) nav.dataset.mobileOpen = String(this.mobileOpen);
      if (button) button.setAttribute('aria-expanded', String(this.mobileOpen));
    },
  }));
});
