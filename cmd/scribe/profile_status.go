package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"strings"

	"github.com/corematch/scribe/internal/profile"
	"github.com/corematch/scribe/internal/protocol"
)

func runProfileStatus(ctx context.Context, args []string, out io.Writer) error {
	if len(args) != 1 {
		return errors.New("usage: scribe profile-status <uuid>")
	}
	id := strings.ToLower(strings.ReplaceAll(args[0], "-", ""))
	if !protocol.ValidProfileID(id) {
		return errors.New("invalid profile UUID")
	}

	legacy, err := profile.New(os.Getenv("SCRIBE_LEGACY_BASE_URL"), profile.Options{})
	if err != nil {
		return errors.New("invalid SCRIBE_LEGACY_BASE_URL")
	}
	armorial, err := profile.New(os.Getenv("SCRIBE_ARMIORIAL_BASE_URL"), profile.Options{})
	if err != nil {
		return errors.New("invalid SCRIBE_ARMIORIAL_BASE_URL")
	}

	oldState := legacy.Lookup(ctx, id)
	newState := armorial.Lookup(ctx, id)
	status := "unknown"
	switch {
	case oldState == profile.Unknown || newState == profile.Unknown:
	case oldState == profile.Present && newState == profile.Present:
		status = "available_in_both"
	case oldState == profile.Present:
		status = "pending_migration"
	case newState == profile.Present:
		status = "armorial_only"
	default:
		status = "not_found"
	}

	return json.NewEncoder(out).Encode(struct {
		ProfileID string           `json:"profile_id"`
		Legacy    profile.Presence `json:"legacy"`
		Armorial  profile.Presence `json:"armorial"`
		Status    string           `json:"status"`
	}{id, oldState, newState, status})
}
