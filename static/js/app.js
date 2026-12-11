(function () {
  // Confirm before destructive actions
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-confirm]');
    if (b && !confirm(b.dataset.confirm)) e.preventDefault();
  });

  // Attendance register: live tally, bulk buttons, and a warning while students are still unmarked
  var reg = document.getElementById('register');
  if (reg) {
    var unmarked = 0;
    var count = function () {
      ['present', 'late', 'absent', 'unmarked'].forEach(function (s) {
        document.getElementById('c' + s[0].toUpperCase() + s.slice(1)).textContent =
          reg.querySelectorAll('input[value="' + s + '"]:checked').length;
      });
      unmarked = reg.querySelectorAll('input[value="unmarked"]:checked').length;
      var note = document.getElementById('unmNote');
      if (note) note.textContent = unmarked ? unmarked + ' student' + (unmarked === 1 ? '' : 's') + ' still unmarked' : 'Everyone is marked';
      reg.classList.toggle('has-unmarked', unmarked > 0);
    };
    reg.addEventListener('change', count);
    reg.querySelectorAll('[data-all]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        reg.querySelectorAll('input[value="' + btn.dataset.all + '"]').forEach(function (r) { r.checked = true; });
        count();
      });
    });
    reg.addEventListener('submit', function (e) {
      if (unmarked && !confirm(unmarked + ' student' + (unmarked === 1 ? ' is' : 's are') +
          ' still unmarked. They will show as pending until you mark them. Save anyway?')) e.preventDefault();
    });
    count();
  }

  // Admin: show roll number and batch only for students
  var sel = document.getElementById('roleSel');
  if (sel) {
    var toggle = function () {
      document.querySelectorAll('.only-student').forEach(function (el) { el.hidden = sel.value !== 'student'; });
    };
    sel.addEventListener('change', toggle);
    toggle();
  }
})();
